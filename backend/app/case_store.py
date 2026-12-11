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
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Callable, Iterator, Sequence

from . import db
from .hdn_schema import ECG_COLUMNS, RawRecord
from .schemas import (
    Alert,
    Driver,
    Entry,
    EntryType,
    Extraction,
    ModelPrediction,
    ModelScore,
    PatientCase,
    PatientProfile,
    PatientSummary,
    RISK_FACTOR_LABELS,
    RiskAssessment,
    RiskFactor,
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
    patient = conn.execute("SELECT name, age, sex FROM patients WHERE id = ?", (case_id,)).fetchone()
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
    risk = _primary_risk(conn, case_id)
    if risk is None and latest is not None:
        risk = RiskAssessment(
            score=latest["score"], ci_lower=latest["ci_lower"], ci_upper=latest["ci_upper"],
            drivers=[Driver(**d) for d in json.loads(latest["drivers"])],
            imputed_fields=json.loads(latest["imputed_fields"]),
            model=latest["model"], assessed_at=latest["assessed_at"],
        )
    return PatientCase(
        case_id=case_id,
        profile=PatientProfile(name=patient["name"], age=patient["age"], sex=patient["sex"]),
        risk_factors=[factors[key] for key in RISK_FACTOR_LABELS if key in factors],
        entries=entries,
        risk=risk,
        model_risks=_model_risks(conn, case_id),
    )


def _alert(row: sqlite3.Row) -> Alert:
    """One stored alert row as the API's Alert (the send error stays in the database)."""
    return Alert(
        alert_id=row["alert_id"], score_before=row["score_before"], score_after=row["score_after"],
        score_threshold=row["score_threshold"], trigger_title=row["trigger_title"], message=row["message"],
        status=row["status"], created_at=row["created_at"],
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
        self, query: str | None = None, limit: int = 50, offset: int = 0, sort: str = "recent"
    ) -> tuple[list[PatientSummary], int]:
        """One page of patients plus the total number of matches. Sorts: "recent"
        (default) is most-recently-active first; "risk" is the primary model's
        full-window prediction first — falling back to the latest assessment —
        with unscored patients last; "name" is alphabetical, unnamed last."""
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
        order, sort_params = "p.updated_at DESC, p.rowid ASC", []
        if sort == "risk":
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
                   COALESCE(p.admission_reason,
                            (SELECT substr(e.content, 1, {SUMMARY_CHARS}) FROM entries e
                              WHERE e.patient_id = p.id AND e.type = 'intake')) AS summary,
                   r.score AS mock_score, r.model AS mock_model,
                   a.created_at AS alerted_at
              FROM patients p
              LEFT JOIN risk_assessments r
                     ON r.id = (SELECT MAX(id) FROM risk_assessments WHERE patient_id = p.id)
              LEFT JOIN alerts a
                     ON a.id = (SELECT MAX(id) FROM alerts WHERE patient_id = p.id)
              {where}
             ORDER BY {order}
             LIMIT ? OFFSET ?"""
        with self._conn() as conn, db.transaction(conn, write=False):
            total = conn.execute(f"SELECT COUNT(*) FROM patients p {where}", params).fetchone()[0]
            rows = conn.execute(sql, [*params, *sort_params, limit, offset]).fetchall()
            scores: dict[str, list[tuple[str, float]]] = {}
            if rows:
                marks = ", ".join("?" * len(rows))
                for pr in conn.execute(
                    f"SELECT patient_id, model, probability FROM model_predictions "
                    f"WHERE cutoff_hours = ? AND patient_id IN ({marks})",
                    [PRIMARY_CUTOFF_HOURS, *[r["id"] for r in rows]],
                ):
                    if pr["model"] not in COMPARISON_ONLY:
                        scores.setdefault(pr["patient_id"], []).append((pr["model"], pr["probability"]))
        items = [
            PatientSummary(
                case_id=row["id"], name=row["name"], age=row["age"], sex=row["sex"], source=row["source"],
                source_ref=row["source_ref"], hospital_num=row["hospital_num"], summary=row["summary"],
                risks=([ModelScore(model=m, score=v) for m, v in sorted(scores[row["id"]], key=lambda x: _order(x[0]))]
                       if row["id"] in scores
                       else [ModelScore(model=row["mock_model"], score=row["mock_score"])]
                       if row["mock_score"] is not None else []),
                alerted_at=row["alerted_at"],
                created_at=row["created_at"], updated_at=row["updated_at"],
            )
            for row in rows
        ]
        return items, total

    # --- writes: each is one atomic transaction ---

    def create_case(
        self, profile: PatientProfile, intake: Entry, extraction: Extraction, assess: Assess
    ) -> PatientCase:
        """Create a patient with its intake note, merged extraction and first risk assessment, or nothing at all."""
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
            _insert_risk(conn, case.case_id, assess(_load_case(conn, case.case_id)))
            return _load_case(conn, case.case_id)

    def add_entry(self, case_id: str, entry: Entry, extraction: Extraction, assess: Assess) -> PatientCase:
        """Append a note, merge its extraction and re-assess, or change nothing. Raises CaseNotFound."""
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
            conn.execute("UPDATE patients SET updated_at = ? WHERE id = ?", (now.isoformat(), case_id))
            if _primary_risk(conn, case_id) is None:
                # A patient scored by the trained model keeps that prediction until new notes can be fed to it.
                _insert_risk(conn, case_id, assess(_load_case(conn, case_id)))
            return _load_case(conn, case_id)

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

    def latest_alert(self, case_id: str) -> Alert | None:
        """The patient's most recent alert, or None when they have never alerted. Raises CaseNotFound."""
        with self._conn() as conn, db.transaction(conn, write=False):
            if conn.execute("SELECT 1 FROM patients WHERE id = ?", (case_id,)).fetchone() is None:
                raise CaseNotFound(case_id)
            row = conn.execute(
                "SELECT * FROM alerts WHERE patient_id = ? ORDER BY id DESC LIMIT 1", (case_id,)
            ).fetchone()
        return _alert(row) if row is not None else None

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
