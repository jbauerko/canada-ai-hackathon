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
- Conflicting information resolves by timestamp: each note records its factors at its own clinical time
  (a triage sheet's assessment time, a document's stated time, else its entry time), and a note only
  overwrites a factor when its time is at least the time that recorded the current information —
  the latest timestamp takes priority, never the latest upload.
- Untouched factors keep their updated_at; overwritten ones get the recording note's time.
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterator, Sequence

from . import config, db, flags, vocabulary
from .hdn_schema import ADMISSION_REASONS, COMORBIDITIES, ECG_COLUMNS, VITAL_UNITS, RawRecord
from .vocabulary import TriageCategories
from .schemas import (
    AdmissionWindow,
    Alert,
    Decision,
    Disagreement,
    Driver,
    Entry,
    EntryType,
    Extraction,
    Measurements,
    ModelFlags,
    ModelPrediction,
    ModelScore,
    PatientCase,
    PatientProfile,
    PatientSummary,
    ProfileUpdate,
    RISK_FACTOR_LABELS,
    RiskAssessment,
    RiskFactor,
    SimulationClock,
    Thresholds,
    TriageAssessmentInput,
    TriageChartMatch,
    utcnow,
)

Assess = Callable[[PatientCase], RiskAssessment]

# The model whose precomputed prediction is the patient's primary risk (`risk`). Every trained model's full-window
# prediction is also returned, in MODEL_ORDER, as `model_risks`.
PRIMARY_MODEL = "embedding"
MODEL_ORDER = ("embedding", "embedding-narrow")  # display order; any other model follows alphabetically
# Stored per patient like the others, but shown only as a footnote under the comparisons, never as a panel or a list score.
COMPARISON_ONLY = frozenset({"base-unmasked"})
PRIMARY_CUTOFF_HOURS = 6.0  # the full information window

SUMMARY_CHARS = 140
MAX_QUERY_CHARS = 100
LANGUAGE = re.compile(r"^[a-z]{2}$")


class CaseNotFound(KeyError):
    """No patient with that id."""


_MEASURE_LABEL = re.compile(r"^(weight|height|bmi)\b", re.IGNORECASE)


def _number(text: str) -> float | None:
    match = re.search(r"\d+(?:\.\d+)?", text or "")
    return float(match.group()) if match else None


def _triage_rows(conn: sqlite3.Connection, case_id: str) -> list:
    """The patient's triage assessments, newest first."""
    return conn.execute(
        """SELECT t.entry_id, t.additional_findings FROM triage_assessments t JOIN entries e ON e.id = t.entry_id
           WHERE e.patient_id = ? ORDER BY t.assessed_at DESC, e.seq DESC""", (case_id,),
    ).fetchall()


def _measurements(conn: sqlite3.Connection, case_id: str) -> Measurements:
    """Weight and height from the newest triage assessment that recorded each (its additional findings)."""
    found: dict[str, float | None] = {}
    for row in _triage_rows(conn, case_id):
        for finding in json.loads(row["additional_findings"]):
            label = str(finding.get("label", "")).strip().lower()
            for prefix, key in (("weight", "weight_kg"), ("height", "height_cm")):
                if label.startswith(prefix) and found.get(key) is None:
                    found[key] = _number(str(finding.get("value", "")))
    return Measurements(**found)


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
    presentation_time: str | None = None,
    income_quintile: int | None = None,
) -> None:
    conn.execute(
        "INSERT INTO patients (id, source, source_ref, name, age, sex, hospital_num, admission_reason, "
        "presenting_complaint, presentation_time, income_quintile, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (case.case_id, source, source_ref, case.profile.name, case.profile.age, case.profile.sex,
         hospital_num, admission_reason, presenting_complaint, presentation_time, income_quintile,
         created_at.isoformat(), created_at.isoformat()),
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
        "assessed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (case_id, risk.score, risk.ci_lower, risk.ci_upper,
         json.dumps([d.model_dump() for d in risk.drivers]), json.dumps(risk.imputed_fields),
         risk.model, risk.assessed_at.isoformat()),
    )
    conn.execute("UPDATE patients SET updated_at = ? WHERE id = ?", (risk.assessed_at.isoformat(), case_id))


def _triage_stamp(assessment: TriageAssessmentInput) -> str:
    return assessment.assessed_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _recorded_at(stamp: str | None) -> datetime | None:
    """A stored timestamp as a datetime; None when absent or unreadable (then conflicts fail open)."""
    try:
        return datetime.fromisoformat(stamp) if stamp else None
    except ValueError:
        return None


def request_score(conn: sqlite3.Connection, case_id: str) -> None:
    conn.execute(
        """INSERT INTO score_jobs (patient_id, revision, status, updated_at) VALUES (?, 1, 'pending', ?)
           ON CONFLICT(patient_id) DO UPDATE SET revision=revision+1, status='pending', updated_at=excluded.updated_at""",
        (case_id, utcnow().isoformat()),
    )


def _insert_triage(
    conn: sqlite3.Connection, case_id: str, entry_id: str, assessment: TriageAssessmentInput
) -> None:
    stamp = _triage_stamp(assessment)
    conn.execute(
        """INSERT INTO triage_assessments
           (entry_id, assessed_at, complaint, narrative, medical_history, medications, allergies,
            social_history, family_history, other_findings, oxygen_saturation, additional_findings, source_text)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (entry_id, stamp, assessment.complaint, assessment.narrative, json.dumps(assessment.medical_history),
         json.dumps(assessment.medications), assessment.allergies, assessment.social_history,
         assessment.family_history, assessment.other_findings, assessment.oxygen_saturation,
         json.dumps([finding.model_dump() for finding in assessment.additional_findings]), assessment.source_text),
    )
    measures = {
        "sbp": assessment.systolic_bp, "dbp": assessment.diastolic_bp, "hr": assessment.heart_rate,
        "respiratory_rate": assessment.respiratory_rate, "temperature": assessment.temperature_c,
    }
    conn.executemany(
        "INSERT INTO vitals (patient_id, measurement_time, vital_type, value, unit, triage_entry_id)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        [(case_id, stamp, kind, value, VITAL_UNITS[kind], entry_id)
         for kind, value in measures.items() if value is not None],
    )


def _insert_initial_triage_categories(
    conn: sqlite3.Connection, case_id: str, assessment: TriageAssessmentInput,
    categories: TriageCategories | None = None,
) -> None:
    """Store the triage record's admission reasons and comorbidities in the model's vocabulary.

    `categories` comes from vocabulary.map_categories (exact matches plus Cohere's grounded mappings), computed
    by the caller before the transaction. Without it, exact vocabulary matches and explicit synonyms only.
    Free text is retained in the assessment either way."""
    categories = categories or vocabulary.exact(assessment)
    conn.executemany("INSERT OR IGNORE INTO admission_reasons VALUES (?, ?)",
                     [(case_id, reason) for reason in categories.admission_reasons if reason in ADMISSION_REASONS])
    conn.executemany("INSERT OR IGNORE INTO comorbidities VALUES (?, ?)",
                     [(case_id, value) for value in categories.comorbidities if value in COMORBIDITIES])


def _merge_documented_conditions(
    conn: sqlite3.Connection, case_id: str, assessment: TriageAssessmentInput,
    categories: TriageCategories | None = None,
) -> None:
    """A later note's triage form: chronic conditions belong to the patient whenever they are documented, so
    its mapped comorbidities merge into the record. Admission reasons stay those of the presentation — a
    reassessment's complaint is not why the patient was admitted."""
    categories = categories or vocabulary.exact(assessment)
    conn.executemany("INSERT OR IGNORE INTO comorbidities VALUES (?, ?)",
                     [(case_id, value) for value in categories.comorbidities if value in COMORBIDITIES])


def _apply_extraction(conn: sqlite3.Connection, case_id: str, extraction: Extraction, at: datetime) -> None:
    """Merge a note's extraction into the chart at the note's own clinical time.

    The timestamp decides conflicts: a factor already recorded by a note with a later time keeps
    its information — the latest timestamp takes priority, never the latest upload — while a note
    recorded at or after it overwrites, and carries its own time as the factor's updated_at."""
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

    recorded = {row["key"]: _recorded_at(row["updated_at"]) for row in
                conn.execute("SELECT key, updated_at FROM risk_factors WHERE patient_id = ?", (case_id,))}
    incoming = {rec.key: rec for rec in extraction.risk_factors}
    for key in RISK_FACTOR_LABELS:
        rec = incoming.get(key)
        if rec is None or rec.quote is None or not rec.quote.strip():
            continue  # not mentioned (or positive without a quote)
        stamp = recorded.get(key)
        if stamp is not None and stamp > at:
            continue  # a later-timestamped note already recorded this factor
        conn.execute(
            "UPDATE risk_factors SET present = ?, value = ?, quote = ?, updated_at = ? "
            "WHERE patient_id = ? AND key = ?",
            (int(rec.present), rec.value, rec.quote, at.isoformat(), case_id, key),
        )


def _order(model: str) -> tuple[int, str]:
    return (MODEL_ORDER.index(model) if model in MODEL_ORDER else len(MODEL_ORDER), model)


def _prediction_risk(row: sqlite3.Row) -> RiskAssessment:
    """A stored prediction as a displayed risk. The trained models give a point probability only, and their drivers
    are the evidence groups' contributions in percentage points."""
    groups = sorted(json.loads(row["group_drivers"]).items(), key=lambda kv: abs(kv[1]), reverse=True)
    return RiskAssessment(
        score=row["probability"],
        drivers=[Driver(feature=name, contribution=value) for name, value in groups],
        driver_unit="probability_points",
        imputed_fields=[],
        model=row["model"],
        assessed_at=row["computed_at"],
    )


def _model_risks(conn: sqlite3.Connection, case_id: str) -> list[RiskAssessment]:
    """Every trained model's full-window prediction for the patient, in display order."""
    rows = conn.execute(
        "SELECT * FROM model_predictions WHERE patient_id = ? AND cutoff_hours = ?",
        (case_id, PRIMARY_CUTOFF_HOURS),
    ).fetchall()
    shown = [r for r in rows if r["model"] not in COMPARISON_ONLY]
    return [_prediction_risk(r) for r in sorted(shown, key=lambda r: _order(r["model"]))]


def _primary_risk(conn: sqlite3.Connection, case_id: str) -> RiskAssessment | None:
    row = conn.execute(
        "SELECT * FROM model_predictions WHERE patient_id = ? AND model = ? AND cutoff_hours = ?",
        (case_id, PRIMARY_MODEL, PRIMARY_CUTOFF_HOURS),
    ).fetchone()
    return _prediction_risk(row) if row is not None else None


def _load_case(conn: sqlite3.Connection, case_id: str) -> PatientCase | None:
    patient = conn.execute(
        "SELECT name, age, sex, presenting_complaint, COALESCE(presentation_time, created_at) AS entered_at FROM patients WHERE id = ?",
        (case_id,),
    ).fetchone()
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
              language=row["language"], created_at=row["created_at"], recorded_at=row["recorded_at"])
        for row in conn.execute(
            """SELECT e.*, t.assessed_at AS recorded_at FROM entries e
               LEFT JOIN triage_assessments t ON t.entry_id = e.id WHERE e.patient_id = ? ORDER BY e.seq""",
            (case_id,),
        )
    ]
    latest = conn.execute(
        "SELECT * FROM risk_assessments WHERE patient_id = ? ORDER BY id DESC LIMIT 1", (case_id,)
    ).fetchone()
    risk = _primary_risk(conn, case_id)
    if risk is None and latest is not None:
        risk = RiskAssessment(
            score=latest["score"], ci_lower=latest["ci_lower"], ci_upper=latest["ci_upper"],
            drivers=[Driver(**d) for d in json.loads(latest["drivers"])],
            imputed_fields=json.loads(latest["imputed_fields"]),
            model=latest["model"], assessed_at=latest["assessed_at"],
        )
    model_risks = _model_risks(conn, case_id)
    model_scores = {r.model: r.score for r in model_risks}
    return PatientCase(
        case_id=case_id,
        entered_at=patient["entered_at"],
        presenting_complaint=patient["presenting_complaint"],
        profile=PatientProfile(name=patient["name"], age=patient["age"], sex=patient["sex"]),
        measurements=_measurements(conn, case_id),
        risk_factors=[factors[key] for key in RISK_FACTOR_LABELS if key in factors],
        entries=entries,
        risk=risk,
        model_risks=model_risks,
        decision=flags.decide(risk.score) if risk is not None else None,
        narrow_decision=flags.decide(model_scores[flags.NARROW]) if flags.NARROW in model_scores else None,
        disagreement=_disagreement(model_scores),
    )


def _alert(row: sqlite3.Row) -> Alert:
    """One stored alert row as the API's Alert (the send error stays in the database)."""
    return Alert(
        alert_id=row["alert_id"], score_before=row["score_before"], score_after=row["score_after"],
        score_threshold=row["score_threshold"], trigger_title=row["trigger_title"], message=row["message"],
        status=row["status"], created_at=row["created_at"],
    )


def _disagreement(scores: dict[str, float], thresholds: Thresholds | None = None) -> Disagreement | None:
    """Narrow vs embedding from a model -> probability map; None unless both have scored."""
    if flags.EMBEDDING not in scores or flags.NARROW not in scores:
        return None
    return flags.compare(scores[flags.EMBEDDING], scores[flags.NARROW], thresholds)


def _waiting(presentation: str | None, clock: float | None) -> bool | None:
    """True while the shared clock is inside the patient's scored window (presentation + 6h): the waiting queue.
    False once it has closed (a recorded patient), for a patient with a presentation time; False for a patient
    without one (no scored window to wait through). None without a clock."""
    if clock is None:
        return None
    if presentation is None:
        return False
    entered = datetime.strptime(presentation, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return entered.timestamp() + PRIMARY_CUTOFF_HOURS * 3600 > clock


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

    def cached_context(self, case_id: str, namespace: str, fingerprint: str) -> str | None:
        """The stored payload for this patient's `namespace` when it was generated from the same inputs."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload FROM context_cache WHERE patient_id=? AND namespace=? AND fingerprint=?",
                (case_id, namespace, fingerprint),
            ).fetchone()
        return row["payload"] if row else None

    def save_context(self, case_id: str, namespace: str, fingerprint: str, payload: str) -> None:
        """Keep the latest generated payload per patient and namespace; a vanished patient is ignored."""
        with self._conn() as conn, db.transaction(conn):
            if conn.execute("SELECT 1 FROM patients WHERE id=?", (case_id,)).fetchone() is None:
                return
            conn.execute(
                """INSERT INTO context_cache (patient_id, namespace, fingerprint, payload, created_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT (patient_id, namespace) DO UPDATE SET
                     fingerprint=excluded.fingerprint, payload=excluded.payload, created_at=excluded.created_at""",
                (case_id, namespace, fingerprint, payload, utcnow().isoformat()),
            )

    def ping(self) -> None:
        with self._conn() as conn:
            conn.execute("SELECT 1").fetchone()

    # --- reads ---

    def get(self, case_id: str) -> PatientCase | None:
        with self._conn() as conn, db.transaction(conn, write=False):
            return _load_case(conn, case_id)

    def presentation_time(self, case_id: str) -> datetime | None:
        with self._conn() as conn:
            row = conn.execute("SELECT presentation_time FROM patients WHERE id = ?", (case_id,)).fetchone()
        return datetime.fromisoformat(row["presentation_time"]) if row and row["presentation_time"] else None

    def simulation_clock(self) -> SimulationClock:
        with self._conn() as conn, db.transaction(conn, write=False):
            row = conn.execute(
                """SELECT MIN(unixepoch(COALESCE(presentation_time, created_at), 'subsec')) AS starts_at,
                          MAX(unixepoch(presentation_time, 'subsec') + ? * 3600) AS model_end,
                          MAX(unixepoch(created_at, 'subsec')) FILTER (WHERE presentation_time IS NULL) AS untimed_end,
                          (SELECT MAX(unixepoch(COALESCE(t.assessed_at, e.created_at), 'subsec'))
                           FROM entries e LEFT JOIN triage_assessments t ON t.entry_id = e.id) AS notes_end,
                          (SELECT MAX(time) FROM (
                              SELECT MAX(result_available_time) AS time FROM labs UNION ALL
                              SELECT MAX(performed_date_time) FROM ecg UNION ALL
                              SELECT MAX(measurement_time) FROM vitals UNION ALL
                              SELECT MAX(order_time) FROM imaging
                           )) AS raw_end
                   FROM patients""",
                (PRIMARY_CUTOFF_HOURS,),
            ).fetchone()
            admissions = []
            for patient in conn.execute(
                """SELECT id, presentation_time FROM patients WHERE presentation_time IS NOT NULL
                   ORDER BY presentation_time DESC, id"""
            ):
                start = datetime.fromisoformat(patient["presentation_time"])
                admissions.append(AdmissionWindow(case_id=patient["id"], starts_at=start,
                                                 ends_at=start + timedelta(hours=PRIMARY_CUTOFF_HOURS)))
        raw_end = datetime.fromisoformat(row["raw_end"]).timestamp() if row["raw_end"] else None
        ends_at = max((value for value in (row["model_end"], row["untimed_end"], row["notes_end"], raw_end)
                       if value is not None), default=None)
        return SimulationClock(
            starts_at=datetime.fromtimestamp(row["starts_at"], timezone.utc) if row["starts_at"] is not None else None,
            ends_at=datetime.fromtimestamp(ends_at, timezone.utc) if ends_at is not None else None,
            admissions=admissions,
        )

    def list_patients(
        self, query: str | None = None, limit: int = 50, offset: int = 0, sort: str = "recent",
        as_of: datetime | None = None,
    ) -> tuple[list[PatientSummary], int]:
        """One page of patients plus the total number of matches. Sorts: "recent"
        (default) is most-recently-active first; "risk" is the primary model's
        full-window prediction first — falling back to the latest assessment —
        with unscored patients last; "name" is alphabetical, unnamed last.
        With as_of (the shared clock's moment) the page is time-aware instead:
        a patient enters at their own recorded triage time, each score is the
        one saved latest by then, and the order follows entry time."""
        text = (query or "").strip()[:MAX_QUERY_CHARS]
        where, params = [], []
        clock = as_of.timestamp() if as_of is not None else None
        entered_at = "unixepoch(COALESCE(p.presentation_time, p.created_at), 'subsec')"
        if clock is not None:
            where.append(f"{entered_at} <= ?")
            params.append(clock)
        if text:
            contains, prefix = f"%{_like(text)}%", f"{_like(text)}%"
            where.append(
                "(p.name LIKE ? ESCAPE '\\' OR p.source_ref LIKE ? ESCAPE '\\' OR p.id LIKE ? ESCAPE '\\' "
                "OR p.admission_reason LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM entries e "
                "WHERE e.patient_id = p.id AND e.type = 'intake' AND e.content LIKE ? ESCAPE '\\'))"
            )
            params.extend([contains, prefix, prefix, contains, contains])
        conditions = "WHERE " + " AND ".join(where) if where else ""
        risk_time = " AND unixepoch(assessed_at, 'subsec') <= ?" if clock is not None else ""
        alert_time = " AND unixepoch(created_at, 'subsec') <= ?" if clock is not None else ""
        # With the clock, entry time is the story; the sorts belong to the
        # time-agnostic list.
        order, sort_params = "p.updated_at DESC, p.rowid ASC", []
        if clock is not None:
            order = f"{entered_at} DESC, p.rowid ASC"
        elif sort == "risk":
            order = (
                "COALESCE((SELECT mp.probability FROM model_predictions mp "
                "          WHERE mp.patient_id = p.id AND mp.model = ? AND mp.cutoff_hours = ?), "
                "         r.score) DESC, p.updated_at DESC, p.rowid ASC"
            )
            sort_params = [PRIMARY_MODEL, PRIMARY_CUTOFF_HOURS]
        elif sort == "name":
            order = "p.name IS NULL, p.name COLLATE NOCASE, p.updated_at DESC, p.rowid ASC"
        sql = f"""
            SELECT p.id, p.name, p.age, p.sex, p.source, p.source_ref, p.hospital_num, p.created_at, p.updated_at,
                   p.presentation_time,
                   COALESCE(p.admission_reason,
                            (SELECT substr(e.content, 1, {SUMMARY_CHARS}) FROM entries e
                              WHERE e.patient_id = p.id AND e.type = 'intake')) AS summary,
                   r.score AS mock_score, r.model AS mock_model,
                   a.created_at AS alerted_at
              FROM patients p
              LEFT JOIN risk_assessments r
                     ON r.id = (SELECT MAX(id) FROM risk_assessments WHERE patient_id = p.id{risk_time})
              LEFT JOIN alerts a
                     ON a.id = (SELECT MAX(id) FROM alerts WHERE patient_id = p.id{alert_time})
              {conditions}
             ORDER BY {order}
             LIMIT ? OFFSET ?"""
        with self._conn() as conn, db.transaction(conn, write=False):
            total = conn.execute(f"SELECT COUNT(*) FROM patients p {conditions}", params).fetchone()[0]
            time_params = [clock, clock] if clock is not None else []
            rows = conn.execute(sql, [*time_params, *params, *sort_params, limit, offset]).fetchall()
            scores: dict[str, list[tuple[str, float]]] = {}
            if rows:
                marks = ", ".join("?" * len(rows))
                ids = [r["id"] for r in rows]
                if clock is None:
                    predictions = conn.execute(
                        f"SELECT patient_id, model, probability FROM model_predictions "
                        f"WHERE cutoff_hours = ? AND patient_id IN ({marks})",
                        [PRIMARY_CUTOFF_HOURS, *ids],
                    )
                else:
                    predictions = conn.execute(
                        f"""WITH current_cutoffs AS (
                                SELECT mp.patient_id, MAX(mp.cutoff_hours) AS cutoff_hours
                                FROM model_predictions mp JOIN patients p ON p.id = mp.patient_id
                                WHERE mp.patient_id IN ({marks})
                                  AND unixepoch(p.presentation_time, 'subsec') + mp.cutoff_hours * 3600 <= ?
                                GROUP BY mp.patient_id
                            )
                            SELECT mp.patient_id, mp.model, mp.probability FROM model_predictions mp
                            JOIN current_cutoffs c ON c.patient_id = mp.patient_id AND c.cutoff_hours = mp.cutoff_hours""",
                        [*ids, clock],
                    )
                for pr in predictions:
                    if pr["model"] not in COMPARISON_ONLY:
                        scores.setdefault(pr["patient_id"], []).append((pr["model"], pr["probability"]))
        thresholds = flags.current()

        def verdict(row):
            by_model = dict(scores.get(row["id"], []))
            embedding = by_model.get(flags.EMBEDDING)
            narrow = by_model.get(flags.NARROW)
            full_flag = flags.decide(embedding, thresholds).flagged if embedding is not None else None
            narrow_flag = flags.decide(narrow, thresholds).flagged if narrow is not None else None
            calls = [call for call in (full_flag, narrow_flag) if call is not None]
            if not by_model and row["mock_score"] is not None:
                calls.append(flags.decide(row["mock_score"], thresholds).flagged)
            disagreement = _disagreement(by_model, thresholds)
            return dict(flagged=any(calls) if calls else None, embedding_flagged=full_flag,
                        narrow_flagged=narrow_flag, flag=disagreement.kind if disagreement else None)

        items = [
            PatientSummary(
                case_id=row["id"], name=row["name"], age=row["age"], sex=row["sex"], source=row["source"],
                source_ref=row["source_ref"], hospital_num=row["hospital_num"], summary=row["summary"],
                risks=([ModelScore(model=m, score=v) for m, v in sorted(scores[row["id"]], key=lambda x: _order(x[0]))]
                       if row["id"] in scores
                       else [ModelScore(model=row["mock_model"], score=row["mock_score"])]
                       if row["mock_score"] is not None else []),
                alerted_at=row["alerted_at"],
                waiting=_waiting(row["presentation_time"], clock),
                created_at=row["created_at"], updated_at=row["updated_at"],
                **verdict(row),
            )
            for row in rows
        ]
        return items, total

    def find_triage_name_matches(self, name: str | None) -> list[TriageChartMatch]:
        """Return possible charts for manual review using only the documented name."""
        def normalize(value: str | None) -> str:
            return " ".join((value or "").casefold().split())

        key = normalize(name)
        if not key:
            return []
        with self._conn() as conn:
            conn.create_function("normalized_name", 1, normalize, deterministic=True)
            rows = conn.execute(
                "SELECT id, name, age, sex FROM patients WHERE normalized_name(name) = ? "
                "ORDER BY updated_at DESC LIMIT 10", (key,)
            ).fetchall()
        return [TriageChartMatch(case_id=row["id"], name=row["name"], age=row["age"], sex=row["sex"]) for row in rows]

    # --- writes: each is one atomic transaction ---

    def create_case(
        self, profile: PatientProfile, intake: Entry, extraction: Extraction, assess: Assess,
        triage: TriageAssessmentInput | None = None, categories: TriageCategories | None = None,
    ) -> PatientCase:
        """Create a patient with its intake note, merged extraction and first risk assessment, or nothing at all."""
        now = utcnow()
        # The intake's information was recorded at the patient's own moment: the triage sheet's assessment
        # time when one was uploaded (also the chart's presentation time), else the intake's own time.
        at = triage.assessed_at.astimezone(timezone.utc) if triage else intake.created_at
        case = PatientCase(
            case_id=uuid.uuid4().hex,
            profile=PatientProfile(name=_clean_name(profile.name), age=profile.age, sex=profile.sex),
            risk_factors=default_risk_factors(at),
            entries=[intake.model_copy(update={"language": intake.language or extraction.language})],
        )
        with self._conn() as conn, db.transaction(conn):
            complaint = " ".join(value for value in (triage.complaint, triage.narrative) if value) if triage else None
            _insert_case(conn, case, created_at=now, hospital_num=config.HOSPITAL_NUM,
                         presenting_complaint=complaint or None,
                         presentation_time=_triage_stamp(triage) if triage else None)
            if triage:
                _insert_triage(conn, case.case_id, intake.entry_id, triage)
                _insert_initial_triage_categories(conn, case.case_id, triage, categories)
                request_score(conn, case.case_id)
            _apply_extraction(conn, case.case_id, extraction, at)
            _insert_risk(conn, case.case_id, assess(_load_case(conn, case.case_id)))
            return _load_case(conn, case.case_id)

    def add_entry(
        self, case_id: str, entry: Entry, extraction: Extraction, assess: Assess,
        triage: TriageAssessmentInput | None = None, categories: TriageCategories | None = None,
    ) -> PatientCase:
        """Append a note, merge its extraction and re-assess, or change nothing. Raises CaseNotFound."""
        now = utcnow()
        with self._conn() as conn, db.transaction(conn):
            patient = conn.execute("SELECT presentation_time FROM patients WHERE id = ?", (case_id,)).fetchone()
            if patient is None:
                raise CaseNotFound(case_id)
            conn.execute(
                "INSERT INTO entries (id, patient_id, type, title, content, language, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (entry.entry_id, case_id, entry.type.value, entry.title, entry.content,
                 _clean_language(entry.language or extraction.language), entry.created_at.isoformat()),
            )
            if triage:
                _insert_triage(conn, case_id, entry.entry_id, triage)
                if patient["presentation_time"] is None:
                    complaint = " ".join(value for value in (triage.complaint, triage.narrative) if value)
                    conn.execute("UPDATE patients SET presentation_time=?, presenting_complaint=? WHERE id=?",
                                 (_triage_stamp(triage), complaint or None, case_id))
                    _insert_initial_triage_categories(conn, case_id, triage, categories)
                else:
                    # The patient already presented: the note's documented history still belongs to the record.
                    _merge_documented_conditions(conn, case_id, triage, categories)
                request_score(conn, case_id)
            # The note's information was recorded at its own documented moment: the triage's assessment
            # time when the entry carries one (a sheet), else the entry's own time.
            at = triage.assessed_at.astimezone(timezone.utc) if triage else entry.created_at
            _apply_extraction(conn, case_id, extraction, at)
            conn.execute("UPDATE patients SET updated_at = ? WHERE id = ?", (now.isoformat(), case_id))
            if _primary_risk(conn, case_id) is None:
                # A patient scored by the trained model keeps that prediction until new notes can be fed to it.
                _insert_risk(conn, case_id, assess(_load_case(conn, case_id)))
            return _load_case(conn, case_id)

    def source_identity(self, case_id: str) -> tuple[str, str | None]:
        """Return the dataset and its encounter ID. App-created charts have no encounter ID."""
        with self._conn() as conn:
            row = conn.execute("SELECT source, source_ref FROM patients WHERE id = ?", (case_id,)).fetchone()
        if row is None:
            raise CaseNotFound(case_id)
        return row["source"], row["source_ref"]

    def update_profile(self, case_id: str, update: ProfileUpdate) -> bool:
        """Apply a clinician's correction; returns True when age or sex changed (the models read both).

        Only fields present in the request change. Weight and height live in the latest triage assessment's
        findings, so they need one; BMI is rewritten alongside them. Raises CaseNotFound and ValueError."""
        sent = update.model_fields_set
        with self._conn() as conn, db.transaction(conn):
            row = conn.execute("SELECT name, age, sex FROM patients WHERE id = ?", (case_id,)).fetchone()
            if row is None:
                raise CaseNotFound(case_id)
            changes: dict[str, object] = {}
            if "name" in sent:
                changes["name"] = _clean_name(update.name)
            if "age" in sent:
                changes["age"] = update.age
            if "sex" in sent:
                changes["sex"] = update.sex
            if "complaint" in sent:
                changes["presenting_complaint"] = (update.complaint or "").strip() or None
            if changes:
                assignments = ", ".join(f"{column} = ?" for column in changes)
                conn.execute(f"UPDATE patients SET {assignments}, updated_at = ? WHERE id = ?",
                             (*changes.values(), utcnow().isoformat(), case_id))
            if sent & {"weight_kg", "height_cm"}:
                rows = _triage_rows(conn, case_id)
                holder = next((r for r in rows if any(_MEASURE_LABEL.match(str(f.get("label", "")).strip())
                                                      for f in json.loads(r["additional_findings"]))), None)
                triage = holder or (rows[-1] if rows else None)  # else the first assessment, the arrival record
                if triage is None:
                    raise ValueError("Weight and height are recorded on a triage assessment, and this chart has none")
                current = _measurements(conn, case_id)
                weight = update.weight_kg if "weight_kg" in sent else current.weight_kg
                height = update.height_cm if "height_cm" in sent else current.height_cm
                findings = [f for f in json.loads(triage["additional_findings"])
                            if not _MEASURE_LABEL.match(str(f.get("label", "")).strip())]
                if weight:
                    findings.append({"label": "Weight", "value": f"{weight:g} kg"})
                if height:
                    findings.append({"label": "Height", "value": f"{height:g} cm"})
                if weight and height:
                    findings.append({"label": "BMI", "value": f"{weight / (height / 100) ** 2:.1f} kg/m²"})
                conn.execute("UPDATE triage_assessments SET additional_findings = ? WHERE entry_id = ?",
                             (json.dumps(findings, ensure_ascii=False), triage["entry_id"]))
                conn.execute("UPDATE patients SET updated_at = ? WHERE id = ?", (utcnow().isoformat(), case_id))
        return ("age" in sent and update.age != row["age"]) or ("sex" in sent and update.sex != row["sex"])

    def delete_case(self, case_id: str) -> bool:
        """Delete a patient and, via ON DELETE CASCADE, every stored row about them.

        Returns False when the patient is unknown; nothing is written either way.
        """
        with self._conn() as conn, db.transaction(conn):
            cursor = conn.execute("DELETE FROM patients WHERE id = ?", (case_id,))
            return cursor.rowcount > 0

    # --- SMS alerts (app/alerting.py evaluates the rule; these read and write the log) ---

    def latest_assessments(self, case_id: str, limit: int = 2) -> list[RiskAssessment]:
        """The patient's most recent assessments, newest first. Raises CaseNotFound."""
        with self._conn() as conn, db.transaction(conn, write=False):
            if conn.execute("SELECT 1 FROM patients WHERE id = ?", (case_id,)).fetchone() is None:
                raise CaseNotFound(case_id)
            rows = conn.execute(
                "SELECT * FROM risk_assessments WHERE patient_id = ? ORDER BY id DESC LIMIT ?",
                (case_id, limit),
            ).fetchall()
        return [
            RiskAssessment(
                score=row["score"], ci_lower=row["ci_lower"], ci_upper=row["ci_upper"],
                drivers=[Driver(**d) for d in json.loads(row["drivers"])],
                imputed_fields=json.loads(row["imputed_fields"]),
                model=row["model"], assessed_at=row["assessed_at"],
            )
            for row in rows
        ]

    def list_alerts(self, case_id: str) -> list[Alert]:
        """The patient's SMS alert log, newest first. Raises CaseNotFound."""
        with self._conn() as conn, db.transaction(conn, write=False):
            if conn.execute("SELECT 1 FROM patients WHERE id = ?", (case_id,)).fetchone() is None:
                raise CaseNotFound(case_id)
            rows = conn.execute(
                "SELECT * FROM alerts WHERE patient_id = ? ORDER BY id DESC", (case_id,)
            ).fetchall()
        return [_alert(row) for row in rows]

    def insert_alert(self, case_id: str, alert: Alert, error: str | None = None) -> None:
        """Store one alert row (the rule already decided and tried to send). Raises CaseNotFound."""
        with self._conn() as conn, db.transaction(conn):
            if conn.execute("SELECT 1 FROM patients WHERE id = ?", (case_id,)).fetchone() is None:
                raise CaseNotFound(case_id)
            conn.execute(
                "INSERT INTO alerts (alert_id, patient_id, score_before, score_after, score_threshold, "
                "trigger_title, message, status, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (alert.alert_id, case_id, alert.score_before, alert.score_after, alert.score_threshold,
                 alert.trigger_title, alert.message, alert.status, error, alert.created_at.isoformat()),
            )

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
    def recompute_flags(conn: sqlite3.Connection, thresholds: Thresholds | None = None,
                        *, patient_id: str | None = None) -> dict[str, int]:
        """(Re)write the narrow-vs-embedding flag for every patient and cutoff hour that has both predictions, from
        the stored probabilities and the given (default: configured) thresholds, inside the caller's transaction.
        Returns how many rows of each kind were written. Run after scoring, and after changing a threshold."""
        th = thresholds or flags.current()
        now = utcnow().isoformat()
        counts: dict[str, int] = {}
        patient_filter = " AND e.patient_id = ?" if patient_id else ""
        params = (flags.NARROW, flags.EMBEDDING, patient_id) if patient_id else (flags.NARROW, flags.EMBEDDING)
        rows = conn.execute(
            "SELECT e.patient_id, e.cutoff_hours, e.probability AS ep, n.probability AS np FROM model_predictions e "
            "JOIN model_predictions n ON n.patient_id = e.patient_id AND n.cutoff_hours = e.cutoff_hours "
            "AND n.model = ? WHERE e.model = ?" + patient_filter, params).fetchall()
        batch = []
        for r in rows:
            d = flags.compare(r["ep"], r["np"], th)
            counts[d.kind] = counts.get(d.kind, 0) + 1
            batch.append((r["patient_id"], r["cutoff_hours"], th.investigate, th.margin, r["ep"], r["np"],
                          int(d.embedding_flagged), int(d.narrow_flagged), d.delta, int(d.narrow_exceeds), d.kind,
                          int(d.raises_flag), now))
        conn.executemany(
            "INSERT INTO model_flags (patient_id, cutoff_hours, investigate_threshold, disagreement_margin, "
            "embedding_probability, narrow_probability, embedding_flagged, narrow_flagged, delta, narrow_exceeds, kind, "
            "raises_flag, computed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (patient_id, cutoff_hours) DO UPDATE SET investigate_threshold = excluded.investigate_threshold, "
            "disagreement_margin = excluded.disagreement_margin, embedding_probability = excluded.embedding_probability, "
            "narrow_probability = excluded.narrow_probability, embedding_flagged = excluded.embedding_flagged, "
            "narrow_flagged = excluded.narrow_flagged, delta = excluded.delta, narrow_exceeds = excluded.narrow_exceeds, "
            "kind = excluded.kind, raises_flag = excluded.raises_flag, computed_at = excluded.computed_at", batch)
        return counts

    def get_flags(self, case_id: str) -> list[ModelFlags] | None:
        """The stored disagreement flags for a patient (all cutoffs), or None if the patient is unknown. `stale` marks
        rows cached under thresholds that differ from the current configuration."""
        th = flags.current()
        with self._conn() as conn, db.transaction(conn, write=False):
            if conn.execute("SELECT 1 FROM patients WHERE id = ?", (case_id,)).fetchone() is None:
                return None
            rows = conn.execute("SELECT * FROM model_flags WHERE patient_id = ? ORDER BY cutoff_hours",
                                (case_id,)).fetchall()
        return [
            ModelFlags(
                kind=r["kind"], embedding_flagged=bool(r["embedding_flagged"]), narrow_flagged=bool(r["narrow_flagged"]),
                delta=r["delta"], narrow_exceeds=bool(r["narrow_exceeds"]), raises_flag=bool(r["raises_flag"]),
                threshold=r["investigate_threshold"], margin=r["disagreement_margin"], cutoff_hours=r["cutoff_hours"],
                embedding_probability=r["embedding_probability"], narrow_probability=r["narrow_probability"],
                computed_at=r["computed_at"],
                stale=abs(r["investigate_threshold"] - th.investigate) > 1e-12 or abs(r["disagreement_margin"] - th.margin) > 1e-12,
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
        raw: RawRecord,
    ) -> None:
        """Insert one fully built patient (case, assessment and raw HDN-shaped record) inside the caller's
        transaction. The raw record is validated against the model's vocabulary first; the database re-checks it."""
        raw.validate()
        _insert_case(conn, case, created_at=created_at, source=source, source_ref=source_ref,
                     hospital_num=hospital_num, admission_reason=admission_reason,
                     presenting_complaint=presenting_complaint, presentation_time=raw.presentation_time,
                     income_quintile=raw.income_quintile)
        pid = case.case_id
        # The imported intake's information was recorded at the encounter's presentation, not at import
        # time: stamp it there so timestamp-based conflicts and the as-of filters see clinical times.
        conn.execute("UPDATE risk_factors SET updated_at = ? WHERE patient_id = ?", (raw.presentation_time, pid))
        conn.executemany("INSERT INTO comorbidities (patient_id, comorbidity) VALUES (?, ?)",
                         [(pid, c) for c in raw.comorbidities])
        conn.executemany("INSERT INTO admission_reasons (patient_id, admission_reason) VALUES (?, ?)",
                         [(pid, r) for r in raw.admission_reasons])
        conn.executemany(
            f"INSERT INTO ecg (patient_id, performed_date_time, {', '.join(ECG_COLUMNS)}) "
            f"VALUES (?, ?, {', '.join('?' * len(ECG_COLUMNS))})",
            [(pid, when, *[columns.get(c) for c in ECG_COLUMNS]) for when, columns in raw.ecgs])
        conn.executemany(
            "INSERT INTO vitals (patient_id, measurement_time, vital_type, value, unit) VALUES (?, ?, ?, ?, ?)",
            [(pid, *row) for row in raw.vitals])
        conn.executemany(
            "INSERT INTO labs (patient_id, lab_id, test_name, value, unit, collection_time, result_available_time) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(pid, *row) for row in raw.labs])
        conn.executemany(
            "INSERT INTO imaging (patient_id, order_id, modality, order_time) VALUES (?, ?, ?, ?)",
            [(pid, *row) for row in raw.imaging])
