"""SQLite-backed patient case store: create / get / list / append, plus extraction merge.

Every public write is ONE transaction covering the note, the merged risk factors and the new risk assessment, so a
failure at any step (including the scorer) leaves the database exactly as it was: no patient without an assessment,
no entry without its merge.

Merge rules (newest evidence wins, silence never negates):
- Profile fields given explicitly (request body) stay authoritative; extracted values only fill still-null fields,
  and an implausible extracted age is ignored rather than stored.
- A factor record carries evidence only when it has a verbatim quote.
  present=true without a quote is discarded (provenance guarantee, also enforced by a CHECK constraint);
  present=false with a quote is an explicit negation and overwrites;
  present=false without a quote means "not mentioned here" and is a no-op.
- Untouched factors keep their updated_at; overwritten ones get a new one.
- Note evidence for the live model (measurements, encounter record) accumulates: exact repeats are skipped and a
  comorbidity or admission reason is recorded once. An imported patient's structured record is presented in the same
  shape, so the live model, what-if and the copilot see imported and app patients alike.
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Callable, Iterator, Sequence

from . import db, model_input
from .observations import BY_KEY as OBS_BY_KEY
from .schemas import (
    CodedItem,
    ComplaintText,
    Driver,
    EcgReading,
    Encounter,
    Entry,
    EntryType,
    Extraction,
    ModelPrediction,
    Observation,
    PatientCase,
    PatientProfile,
    PatientSummary,
    RISK_FACTOR_LABELS,
    RiskAssessment,
    RiskFactor,
    utcnow,
)

Assess = Callable[[PatientCase], RiskAssessment]

# The model whose precomputed prediction is the patient's displayed risk. Every other model's predictions are
# stored alongside it but not shown yet.
PRIMARY_MODEL = "embedding"
PRIMARY_CUTOFF_HOURS = 6.0  # the full information window

SUMMARY_CHARS = 140
MAX_QUERY_CHARS = 100
LANGUAGE = re.compile(r"^[a-z]{2}$")


class CaseNotFound(KeyError):
    """No patient with that id."""


def _clean_name(name: str | None) -> str | None:
    cleaned = (name or "").strip()
    return cleaned or None


def _clean_language(language: str | None) -> str | None:
    cleaned = (language or "").strip().lower()
    return cleaned if LANGUAGE.match(cleaned) else None  # the model may return something that is not ISO-639-1


def default_risk_factors(now: datetime) -> list[RiskFactor]:
    return [
        RiskFactor(key=key, label=label, present=False, updated_at=now)
        for key, label in RISK_FACTOR_LABELS.items()
    ]


# ---------- row-level helpers (all take an open connection inside the caller's transaction) ----------

def _insert_case(
    conn: sqlite3.Connection,
    case: PatientCase,
    *,
    created_at: datetime,
    source: str = "app",
    source_ref: str | None = None,
    hospital_num: int | None = None,
    admission_reason: str | None = None,
    presenting_complaint: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO patients (id, source, source_ref, name, age, sex, hospital_num, admission_reason, "
        "presenting_complaint, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (case.case_id, source, source_ref, case.profile.name, case.profile.age, case.profile.sex,
         hospital_num, admission_reason, presenting_complaint, created_at.isoformat(), created_at.isoformat()),
    )
    conn.executemany(
        "INSERT INTO risk_factors (patient_id, key, present, value, quote, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        [(case.case_id, f.key, int(f.present), f.value, f.quote, f.updated_at.isoformat())
         for f in case.risk_factors],
    )
    conn.executemany(
        "INSERT INTO entries (id, patient_id, type, title, content, language, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(e.entry_id, case.case_id, e.type.value, e.title, e.content, _clean_language(e.language),
          e.created_at.isoformat()) for e in case.entries],
    )
    if case.risk is not None:
        _insert_risk(conn, case.case_id, case.risk)


def _insert_risk(conn: sqlite3.Connection, case_id: str, risk: RiskAssessment) -> None:
    conn.execute(
        "INSERT INTO risk_assessments (patient_id, score, ci_lower, ci_upper, drivers, imputed_fields, model, "
        "assessed_at, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (case_id, risk.score,
         risk.score if risk.ci_lower is None else risk.ci_lower,  # point probability: a zero-width interval
         risk.score if risk.ci_upper is None else risk.ci_upper,
         json.dumps([d.model_dump() for d in risk.drivers]), json.dumps(risk.imputed_fields),
         risk.model, risk.assessed_at.isoformat(), risk.model_dump_json()),
    )
    conn.execute("UPDATE patients SET updated_at = ? WHERE id = ?", (risk.assessed_at.isoformat(), case_id))


def _apply_extraction(conn: sqlite3.Connection, case_id: str, extraction: Extraction, now: datetime) -> None:
    current = conn.execute("SELECT name, age, sex FROM patients WHERE id = ?", (case_id,)).fetchone()
    fills: dict[str, object] = {}
    if current["name"] is None and _clean_name(extraction.name):
        fills["name"] = _clean_name(extraction.name)
    if current["age"] is None and extraction.age is not None and 0 <= extraction.age <= 130:
        fills["age"] = extraction.age
    if current["sex"] is None and extraction.sex is not None:
        fills["sex"] = extraction.sex
    for column, value in fills.items():  # column names come from the three literals above, never from input
        conn.execute(f"UPDATE patients SET {column} = ? WHERE id = ?", (value, case_id))

    incoming = {rec.key: rec for rec in extraction.risk_factors}
    for key in RISK_FACTOR_LABELS:
        rec = incoming.get(key)
        if rec is None or rec.quote is None or not rec.quote.strip():
            continue  # not mentioned (or positive without a quote)
        conn.execute(
            "UPDATE risk_factors SET present = ?, value = ?, quote = ?, updated_at = ? "
            "WHERE patient_id = ? AND key = ?",
            (int(rec.present), rec.value, rec.quote, now.isoformat(), case_id, key),
        )


def _stored_evidence(conn: sqlite3.Connection, case_id: str) -> tuple[list[Observation], Encounter]:
    row = conn.execute("SELECT observations, encounter FROM case_evidence WHERE patient_id = ?",
                       (case_id,)).fetchone()
    if row is None:
        return [], Encounter()
    return ([Observation.model_validate(o) for o in json.loads(row["observations"])],
            Encounter.model_validate_json(row["encounter"]))


def _merge_evidence(
    conn: sqlite3.Connection, case_id: str, observations: Sequence[Observation], encounter: Encounter | None,
    now: datetime,
) -> None:
    if not observations and (encounter is None or encounter == Encounter()):
        return
    have_obs, enc = _stored_evidence(conn, case_id)
    seen = {(o.key, o.value, o.time_hours, o.quote) for o in have_obs}
    for o in observations:
        if (o.key, o.value, o.time_hours, o.quote) not in seen:
            have_obs.append(o)
            seen.add((o.key, o.value, o.time_hours, o.quote))
    if encounter is not None:
        texts = {c.text for c in enc.complaints}
        enc.complaints += [c for c in encounter.complaints if c.text not in texts]
        for name in ("comorbidities", "admission_reasons"):
            have = {i.value for i in getattr(enc, name)}
            getattr(enc, name).extend(i for i in getattr(encounter, name) if i.value not in have)
        sig = lambda e: e.model_dump(exclude={"entry_id"})  # noqa: E731
        have_ecg = [sig(e) for e in enc.ecgs]
        enc.ecgs += [e for e in encounter.ecgs if sig(e) not in have_ecg]
        have_img = {(i.value, i.quote) for i in enc.imaging}
        enc.imaging += [i for i in encounter.imaging if (i.value, i.quote) not in have_img]
    conn.execute(
        "INSERT INTO case_evidence (patient_id, observations, encounter, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (patient_id) DO UPDATE SET observations = excluded.observations, "
        "encounter = excluded.encounter, updated_at = excluded.updated_at",
        (case_id, json.dumps([o.model_dump(mode="json") for o in have_obs]), enc.model_dump_json(),
         now.isoformat()),
    )


# An imported patient's structured record, in the shape the note extractor produces. Units already match the
# observation catalogue's canonical (SI) units.
IMPORTED_LABS = {
    "troponin_i_ng_l": "hs_troponin_i",
    "creatinine_umol_l": "creatinine",
    "wbc_10e9_l": "wbc",
    "glucose_mmol_l": "glucose",
    "hemoglobin_g_l": "hemoglobin",
    "potassium_mmol_l": "potassium",
}
IMPORTED_VITALS = {
    "heart_rate": "heart_rate",
    "systolic_bp": "systolic_bp",
    "diastolic_bp": "diastolic_bp",
    "oxygen_saturation": "spo2",
    "respiratory_rate": "respiratory_rate",
    "temperature_c": "temperature",
}


def _imported_evidence(conn: sqlite3.Connection, case_id: str, entry_id: str,
                       at: datetime) -> tuple[list[Observation], Encounter]:
    def obs(key: str, value: float, hours: float, quote: str) -> Observation:
        spec = OBS_BY_KEY[key]
        return Observation(key=key, label=spec.label, group=spec.group, unit=spec.unit, value=float(value),
                           quote=quote, entry_id=entry_id, time_hours=hours, recorded_at=at)

    observations = []
    for row in conn.execute("SELECT * FROM vitals WHERE patient_id = ? ORDER BY hours_from_admission", (case_id,)):
        for column, key in IMPORTED_VITALS.items():
            if row[column] is not None:
                observations.append(obs(key, row[column], row["hours_from_admission"],
                                        f"record: {column} {row[column]:g} at {row['hours_from_admission']:g} h"))
    for row in conn.execute("SELECT * FROM lab_results WHERE patient_id = ? ORDER BY hours_from_admission",
                            (case_id,)):
        if row["lab_name"] in IMPORTED_LABS:
            observations.append(obs(IMPORTED_LABS[row["lab_name"]], row["value"], row["hours_from_admission"],
                                    f"record: {row['lab_name']} {row['value']:g} at {row['hours_from_admission']:g} h"))

    patient = conn.execute("SELECT admission_reason, presenting_complaint FROM patients WHERE id = ?",
                           (case_id,)).fetchone()
    enc = Encounter()
    if patient["presenting_complaint"]:
        enc.complaints.append(ComplaintText(text=patient["presenting_complaint"], entry_id=entry_id))
    reason = model_input.ADMISSION_REASON.get(patient["admission_reason"] or "")
    if reason:
        enc.admission_reasons.append(CodedItem(value=reason, quote=patient["admission_reason"], entry_id=entry_id))
    for row in conn.execute("SELECT condition FROM patient_conditions WHERE patient_id = ? ORDER BY condition",
                            (case_id,)):
        if row["condition"] in model_input.COMORBIDITY:
            enc.comorbidities.append(CodedItem(value=model_input.COMORBIDITY[row["condition"]],
                                               quote=f"record: {row['condition']}", entry_id=entry_id))
    for row in conn.execute("SELECT * FROM ecg_findings WHERE patient_id = ? ORDER BY hours_from_admission",
                            (case_id,)):
        if row["finding"] in model_input.ECG:  # one finding fills only the column it states
            column, value = model_input.ECG[row["finding"]]
            enc.ecgs.append(EcgReading(time_hours=row["hours_from_admission"], quote=f"record: {row['finding']}",
                                       entry_id=entry_id, **{column: value}))
    for row in conn.execute("SELECT * FROM imaging_orders WHERE patient_id = ? ORDER BY hours_from_admission",
                            (case_id,)):
        if row["order_name"] in model_input.IMAGING:
            enc.imaging.append(CodedItem(value=model_input.IMAGING[row["order_name"]],
                                         quote=f"record: {row['order_name']}", entry_id=entry_id,
                                         time_hours=row["hours_from_admission"]))
    return observations, enc


def _primary_risk(conn: sqlite3.Connection, case_id: str) -> RiskAssessment | None:
    """The primary model's precomputed prediction as the displayed risk. It gives a point probability only, and
    its drivers are the evidence groups' contributions in percentage points."""
    row = conn.execute(
        "SELECT * FROM model_predictions WHERE patient_id = ? AND model = ? AND cutoff_hours = ?",
        (case_id, PRIMARY_MODEL, PRIMARY_CUTOFF_HOURS),
    ).fetchone()
    if row is None:
        return None
    groups = sorted(json.loads(row["group_drivers"]).items(), key=lambda kv: abs(kv[1]), reverse=True)
    return RiskAssessment(
        score=row["probability"],
        drivers=[Driver(feature=name, contribution=value) for name, value in groups],
        driver_unit="probability_points",
        imputed_fields=[],
        model=row["model"],
        assessed_at=row["computed_at"],
    )


def _load_case(conn: sqlite3.Connection, case_id: str) -> PatientCase | None:
    patient = conn.execute("SELECT name, age, sex, source, created_at FROM patients WHERE id = ?",
                           (case_id,)).fetchone()
    if patient is None:
        return None
    factors = {
        row["key"]: RiskFactor(
            key=row["key"], label=RISK_FACTOR_LABELS[row["key"]], present=bool(row["present"]),
            value=row["value"], quote=row["quote"], updated_at=row["updated_at"],
        )
        for row in conn.execute("SELECT * FROM risk_factors WHERE patient_id = ?", (case_id,))
        if row["key"] in RISK_FACTOR_LABELS
    }
    entries = [
        Entry(entry_id=row["id"], type=EntryType(row["type"]), title=row["title"], content=row["content"],
              language=row["language"], created_at=row["created_at"])
        for row in conn.execute("SELECT * FROM entries WHERE patient_id = ? ORDER BY seq", (case_id,))
    ]
    latest = conn.execute(
        "SELECT * FROM risk_assessments WHERE patient_id = ? ORDER BY id DESC LIMIT 1", (case_id,)
    ).fetchone()
    # A live trained-model assessment (stored with its full detail) reflects every note, so it outranks the
    # precomputed prediction, which in turn outranks a mock assessment.
    detail = (RiskAssessment.model_validate_json(latest["detail"])
              if latest is not None and latest["detail"] is not None else None)
    risk = detail if detail is not None and detail.model != "mock" else None
    risk = risk or _primary_risk(conn, case_id) or detail
    if risk is None and latest is not None:  # rows written before schema v3
        risk = RiskAssessment(
            score=latest["score"], ci_lower=latest["ci_lower"], ci_upper=latest["ci_upper"],
            drivers=[Driver(**d) for d in json.loads(latest["drivers"])],
            imputed_fields=json.loads(latest["imputed_fields"]),
            model=latest["model"], assessed_at=latest["assessed_at"],
        )
    observations, encounter = [], Encounter()
    if patient["source"] != "app" and entries:
        observations, encounter = _imported_evidence(conn, case_id, entries[0].entry_id, patient["created_at"])
    noted_obs, noted_enc = _stored_evidence(conn, case_id)
    observations += noted_obs
    for name in ("complaints", "comorbidities", "admission_reasons", "ecgs", "imaging"):
        getattr(encounter, name).extend(getattr(noted_enc, name))
    return PatientCase(
        case_id=case_id,
        profile=PatientProfile(name=patient["name"], age=patient["age"], sex=patient["sex"]),
        risk_factors=[factors[key] for key in RISK_FACTOR_LABELS if key in factors],
        entries=entries,
        risk=risk,
        observations=observations,
        encounter=encounter,
    )


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---------- the store ----------

class CaseStore:
    def __init__(self, path: str) -> None:
        self.path = str(path)

    def init(self) -> int:
        """Create or upgrade the schema and verify the file. Call once at startup. Returns the schema version."""
        version = db.migrate(self.path)
        db.check_integrity(self.path)
        return version

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = db.connect(self.path)
        try:
            yield conn
        finally:
            conn.close()

    def ping(self) -> None:
        with self._conn() as conn:
            conn.execute("SELECT 1").fetchone()

    # --- reads ---

    def get(self, case_id: str) -> PatientCase | None:
        with self._conn() as conn, db.transaction(conn, write=False):
            return _load_case(conn, case_id)

    def list_patients(
        self, query: str | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[list[PatientSummary], int]:
        """One page of patients, most recently active first, plus the total number of matches."""
        text = (query or "").strip()[:MAX_QUERY_CHARS]
        where, params = "", []
        if text:
            contains, prefix = f"%{_like(text)}%", f"{_like(text)}%"
            where = (
                "WHERE (p.name LIKE ? ESCAPE '\\' OR p.source_ref LIKE ? ESCAPE '\\' OR p.id LIKE ? ESCAPE '\\' "
                "OR p.admission_reason LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM entries e "
                "WHERE e.patient_id = p.id AND e.type = 'intake' AND e.content LIKE ? ESCAPE '\\'))"
            )
            params = [contains, prefix, prefix, contains, contains]
        sql = f"""
            SELECT p.id, p.name, p.age, p.sex, p.source, p.source_ref, p.hospital_num, p.created_at, p.updated_at,
                   COALESCE(p.admission_reason,
                            (SELECT substr(e.content, 1, {SUMMARY_CHARS}) FROM entries e
                              WHERE e.patient_id = p.id AND e.type = 'intake')) AS summary,
                   -- same precedence as _load_case: live trained-model assessment, precomputed, latest
                   CASE WHEN r.detail IS NOT NULL AND r.model <> 'mock' THEN r.score
                        ELSE COALESCE(mp.probability, r.score) END AS risk_score,
                   CASE WHEN r.detail IS NOT NULL AND r.model <> 'mock' THEN r.model
                        WHEN mp.id IS NOT NULL THEN mp.model ELSE r.model END AS risk_model
              FROM patients p
              LEFT JOIN model_predictions mp
                     ON mp.patient_id = p.id AND mp.model = ? AND mp.cutoff_hours = ?
              LEFT JOIN risk_assessments r
                     ON r.id = (SELECT MAX(id) FROM risk_assessments WHERE patient_id = p.id)
              {where}
             ORDER BY p.updated_at DESC, p.rowid ASC
             LIMIT ? OFFSET ?"""
        with self._conn() as conn, db.transaction(conn, write=False):
            total = conn.execute(f"SELECT COUNT(*) FROM patients p {where}", params).fetchone()[0]
            rows = conn.execute(sql, [PRIMARY_MODEL, PRIMARY_CUTOFF_HOURS, *params, limit, offset]).fetchall()
        items = [
            PatientSummary(
                case_id=row["id"], name=row["name"], age=row["age"], sex=row["sex"], source=row["source"],
                source_ref=row["source_ref"], hospital_num=row["hospital_num"], summary=row["summary"],
                risk_score=row["risk_score"], risk_model=row["risk_model"],
                created_at=row["created_at"], updated_at=row["updated_at"],
            )
            for row in rows
        ]
        return items, total

    # --- writes: each is one atomic transaction ---

    def create_case(
        self, profile: PatientProfile, intake: Entry, extraction: Extraction, assess: Assess,
        observations: Sequence[Observation] = (), encounter: Encounter | None = None,
    ) -> PatientCase:
        """Create a patient with its intake note, merged extraction and note evidence and first risk assessment,
        or nothing at all."""
        now = utcnow()
        case = PatientCase(
            case_id=uuid.uuid4().hex,
            profile=PatientProfile(name=_clean_name(profile.name), age=profile.age, sex=profile.sex),
            risk_factors=default_risk_factors(now),
            entries=[intake.model_copy(update={"language": intake.language or extraction.language})],
        )
        with self._conn() as conn, db.transaction(conn):
            _insert_case(conn, case, created_at=now)
            _apply_extraction(conn, case.case_id, extraction, now)
            _merge_evidence(conn, case.case_id, observations, encounter, now)
            _insert_risk(conn, case.case_id, assess(_load_case(conn, case.case_id)))
            return _load_case(conn, case.case_id)

    def add_entry(
        self, case_id: str, entry: Entry, extraction: Extraction, assess: Assess,
        observations: Sequence[Observation] = (), encounter: Encounter | None = None, live_model: bool = False,
    ) -> PatientCase:
        """Append a note, merge its extraction and evidence and re-assess, or change nothing. Raises CaseNotFound.
        live_model: the assessor is a trained model that reads note evidence, so it re-scores even a patient
        that has a precomputed prediction."""
        now = utcnow()
        with self._conn() as conn, db.transaction(conn):
            if conn.execute("SELECT 1 FROM patients WHERE id = ?", (case_id,)).fetchone() is None:
                raise CaseNotFound(case_id)
            conn.execute(
                "INSERT INTO entries (id, patient_id, type, title, content, language, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (entry.entry_id, case_id, entry.type.value, entry.title, entry.content,
                 _clean_language(entry.language or extraction.language), entry.created_at.isoformat()),
            )
            _apply_extraction(conn, case_id, extraction, now)
            _merge_evidence(conn, case_id, observations, encounter, now)
            conn.execute("UPDATE patients SET updated_at = ? WHERE id = ?", (now.isoformat(), case_id))
            if live_model or _primary_risk(conn, case_id) is None:
                # A patient scored by the trained model keeps that prediction until new notes can be fed to it.
                _insert_risk(conn, case_id, assess(_load_case(conn, case_id)))
            return _load_case(conn, case_id)

    # --- precomputed model predictions ---

    def get_predictions(self, case_id: str) -> list[ModelPrediction] | None:
        """Every stored prediction for a patient (all models, all cutoffs), or None if the patient is unknown."""
        with self._conn() as conn, db.transaction(conn, write=False):
            if conn.execute("SELECT 1 FROM patients WHERE id = ?", (case_id,)).fetchone() is None:
                return None
            rows = conn.execute(
                "SELECT * FROM model_predictions WHERE patient_id = ? ORDER BY model, cutoff_hours", (case_id,)
            ).fetchall()
        return [
            ModelPrediction(
                model=r["model"], cutoff_hours=r["cutoff_hours"], probability=r["probability"],
                baseline=r["baseline"], group_drivers=json.loads(r["group_drivers"]),
                top_features=[tuple(x) for x in json.loads(r["top_features"])],
                artifact_sha256=r["artifact_sha256"], computed_at=r["computed_at"],
            )
            for r in rows
        ]

    @staticmethod
    def save_predictions(conn: sqlite3.Connection, rows: Sequence[tuple]) -> None:
        """Insert or replace predictions inside the caller's transaction. Each row is (patient_id, model,
        cutoff_hours, probability, baseline, group_drivers: dict, top_features: list, artifact_sha256,
        computed_at: datetime)."""
        conn.executemany(
            "INSERT INTO model_predictions (patient_id, model, cutoff_hours, probability, baseline, group_drivers, "
            "top_features, artifact_sha256, computed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (patient_id, model, cutoff_hours) DO UPDATE SET probability = excluded.probability, "
            "baseline = excluded.baseline, group_drivers = excluded.group_drivers, "
            "top_features = excluded.top_features, artifact_sha256 = excluded.artifact_sha256, "
            "computed_at = excluded.computed_at",
            [(pid, model, hours, prob, base, json.dumps(groups), json.dumps(features), sha, at.isoformat())
             for pid, model, hours, prob, base, groups, features, sha, at in rows],
        )

    # --- bulk import support (used by app/importer.py) ---

    @contextmanager
    def bulk_write(self) -> Iterator[sqlite3.Connection]:
        """One write transaction for a whole import: all rows commit together or none do."""
        with self._conn() as conn, db.transaction(conn):
            yield conn

    @staticmethod
    def imported_refs(conn: sqlite3.Connection, source: str) -> set[str]:
        return {row[0] for row in conn.execute("SELECT source_ref FROM patients WHERE source = ?", (source,))}

    @staticmethod
    def insert_imported(
        conn: sqlite3.Connection,
        case: PatientCase,
        *,
        created_at: datetime,
        source: str,
        source_ref: str,
        hospital_num: int | None,
        admission_reason: str | None,
        presenting_complaint: str | None,
        conditions: Sequence[str],
        vitals: Sequence[tuple],
        labs: Sequence[tuple],
        ecgs: Sequence[tuple],
        imaging: Sequence[tuple],
    ) -> None:
        """Insert one fully built patient (case, assessment and structured record) inside the caller's transaction.
        vitals rows: (hours, heart_rate, systolic_bp, diastolic_bp, oxygen_saturation, respiratory_rate,
        temperature_c); labs: (lab_name, hours, value); ecgs: (hours, finding); imaging: (hours, order_name)."""
        _insert_case(conn, case, created_at=created_at, source=source, source_ref=source_ref,
                     hospital_num=hospital_num, admission_reason=admission_reason,
                     presenting_complaint=presenting_complaint)
        pid = case.case_id
        conn.executemany("INSERT INTO patient_conditions (patient_id, condition) VALUES (?, ?)",
                         [(pid, c) for c in conditions])
        conn.executemany(
            "INSERT INTO vitals (patient_id, hours_from_admission, heart_rate, systolic_bp, diastolic_bp, "
            "oxygen_saturation, respiratory_rate, temperature_c) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(pid, *row) for row in vitals])
        conn.executemany(
            "INSERT INTO lab_results (patient_id, lab_name, hours_from_admission, value) VALUES (?, ?, ?, ?)",
            [(pid, *row) for row in labs])
        conn.executemany(
            "INSERT INTO ecg_findings (patient_id, hours_from_admission, finding) VALUES (?, ?, ?)",
            [(pid, *row) for row in ecgs])
        conn.executemany(
            "INSERT INTO imaging_orders (patient_id, hours_from_admission, order_name) VALUES (?, ?, ?)",
            [(pid, *row) for row in imaging])
