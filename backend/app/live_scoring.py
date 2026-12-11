"""Review-confirmed structured evidence and local Second Look scoring."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from . import model_input, predictions
from .case_store import CaseNotFound, CaseStore, request_score
from .hdn_schema import ECG_COLUMNS, ECG_VALUES, LAB_UNITS
from .schemas import utcnow

logger = logging.getLogger(__name__)

# A burst of saves (a multi-document upload is a dozen writes) must become ONE scoring run. A job is only picked up once
# it has been quiet this long: a run that started mid-burst would have its result discarded when the next save bumped the
# revision, and the whole run would be paid for twice.
SETTLE_SECONDS = 4.0


class LabEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["lab"]
    result_id: str = Field(min_length=1, max_length=100)
    test_name: str
    value: float = Field(allow_inf_nan=False)
    collected_at: AwareDatetime
    resulted_at: AwareDatetime

    @model_validator(mode="after")
    def validate_lab(self):
        if self.test_name not in LAB_UNITS:
            raise ValueError("Unsupported laboratory test")
        if self.resulted_at < self.collected_at or self.resulted_at > utcnow():
            raise ValueError("Result time must be recorded after collection and cannot be in the future")
        return self


class EcgEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["ecg"]
    performed_at: AwareDatetime
    findings: dict[str, str] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_ecg(self):
        if self.performed_at > utcnow() or any(value not in ECG_VALUES.get(key, ()) for key, value in self.findings.items()):
            raise ValueError("Enter recorded ECG findings in the supported vocabulary")
        return self


Evidence = Annotated[LabEvidence | EcgEvidence, Field(discriminator="kind")]


def _stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def save(store: CaseStore, case_id: str, evidence: Evidence) -> None:
    with store.bulk_write() as conn:
        patient = conn.execute("SELECT presentation_time FROM patients WHERE id=?", (case_id,)).fetchone()
        if patient is None:
            raise CaseNotFound(case_id)
        first = _stamp(evidence.collected_at if isinstance(evidence, LabEvidence) else evidence.performed_at)
        if patient[0] is None or first < patient[0]:
            raise ValueError("Evidence time must be at or after the patient's recorded triage time")
        if isinstance(evidence, LabEvidence):
            row = (evidence.test_name, evidence.value, LAB_UNITS[evidence.test_name], first, _stamp(evidence.resulted_at))
            existing = conn.execute(
                """SELECT test_name,value,unit,collection_time,result_available_time
                   FROM labs WHERE patient_id=? AND lab_id=?""", (case_id, evidence.result_id),
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO labs (patient_id,lab_id,test_name,value,unit,collection_time,result_available_time) VALUES (?,?,?,?,?,?,?)",
                    (case_id, evidence.result_id, *row),
                )
            elif tuple(existing) != row:
                # A newer result for the same ID takes precedence silently; an older one is
                # silently ignored (the stored result keeps precedence). The UTC stamps compare
                # lexicographically.
                if _stamp(evidence.resulted_at) < existing["result_available_time"]:
                    return
                conn.execute(
                    """UPDATE labs SET test_name=?,value=?,unit=?,collection_time=?,result_available_time=?
                       WHERE patient_id=? AND lab_id=?""",
                    (*row, case_id, evidence.result_id),
                )
            else:
                return  # already saved verbatim — nothing to do
        else:
            fields = [evidence.findings.get(key) for key in ECG_COLUMNS]
            columns = ", ".join(ECG_COLUMNS)
            marks = ", ".join("?" for _ in ECG_COLUMNS)
            existing = conn.execute(
                f"SELECT {columns} FROM ecg WHERE patient_id=? AND performed_date_time=?", (case_id, first)
            ).fetchall()
            if tuple(fields) in map(tuple, existing):
                return
            if existing:
                raise ValueError("An ECG with different findings already exists at this time")
            conn.execute(f"INSERT INTO ecg (patient_id,performed_date_time,{columns}) VALUES (?,?,{marks})",
                         (case_id, first, *fields))
        conn.execute("UPDATE patients SET updated_at=? WHERE id=?", (utcnow().isoformat(), case_id))
        request_score(conn, case_id)


def status(store: CaseStore, case_id: str) -> dict:
    with store._conn() as conn:
        row = conn.execute(
            "SELECT j.status,j.revision FROM patients p LEFT JOIN score_jobs j ON j.patient_id=p.id WHERE p.id=?",
            (case_id,),
        ).fetchone()
    if row is None:
        raise CaseNotFound(case_id)
    return {"status": row["status"], "revision": row["revision"]}


def retry(store: CaseStore, case_id: str) -> None:
    with store.bulk_write() as conn:
        row = conn.execute(
            """SELECT p.presentation_time, j.status FROM patients p LEFT JOIN score_jobs j ON j.patient_id=p.id
               WHERE p.id=?""", (case_id,),
        ).fetchone()
        if row is None:
            raise CaseNotFound(case_id)
        if row["presentation_time"] is None:
            raise ValueError("Record a triage time before requesting scoring")
        if row["status"] != "pending":
            request_score(conn, case_id)


def _run(store: CaseStore, case_id: str, source: str, presentation: str) -> list[tuple]:
    from model import run_models
    import suite

    models_dir = run_models.HERE / "models"
    names = ("embedding", "embedding-narrow")
    manifests = run_models.find_models(models_dir, names)
    for name, manifest in manifests.items():
        run_models.check_versions(name, manifest)
    # allow_download: a fresh checkout fetches the 1.3 GB encoder on the first
    # score (like scripts/score_patients.py) instead of exiting — the missing-
    # asset SystemExit escapes the worker's except-Exception and kills the app.
    bge = run_models.ensure_bge(manifests, run_models.BGE_DIR, True)
    now = utcnow()
    start = datetime.fromisoformat(presentation)
    horizon = min(6, max(0, (now - start).total_seconds() / 3600))
    with TemporaryDirectory(prefix="second-look-case-") as work:
        root = Path(work)
        tables = root / "tables"
        with store._conn() as conn:
            export = model_input.export_tables(conn, source, tables, patient_id=case_id)
            stamps = conn.execute(
                """SELECT result_available_time AS time FROM labs WHERE patient_id=?
                   UNION SELECT performed_date_time FROM ecg WHERE patient_id=?
                   UNION SELECT measurement_time FROM vitals WHERE patient_id=?""",
                (case_id, case_id, case_id),
            ).fetchall()
            previous_cutoffs = [row[0] for row in conn.execute(
                "SELECT cutoff_hours FROM model_predictions WHERE patient_id=? AND model='embedding'", (case_id,),
            )]
        if export.patients != 1:
            raise ValueError("No model-compatible encounter")
        event_hours = [(datetime.fromisoformat(row["time"]) - start).total_seconds() / 3600 for row in stamps]
        candidates = set(previous_cutoffs) | {index / 4 for index in range(25)} | set(event_hours)
        cutoffs = sorted(hour for hour in candidates if 0 <= hour <= horizon)
        rows = []
        for name in names:
            artifact = models_dir / name
            output = root / name
            suite.predict_all(artifact, tables, (0.0, 1.0), output, bge, 2, shap=True, as_of=cutoffs,
                              embed_cache=root / "embeddings")
            rows += predictions.read_outputs(
                name, output, cutoffs, export.encounter_to_patient, predictions.artifact_fingerprint(artifact), now,
            )
        return rows


def run_pending(store: CaseStore, settle_seconds: float = SETTLE_SECONDS) -> None:
    quiet_before = (utcnow() - timedelta(seconds=settle_seconds)).isoformat()
    with store._conn() as conn:
        job = conn.execute(
            """SELECT j.patient_id,j.revision,p.source,p.presentation_time FROM score_jobs j
               JOIN patients p ON p.id=j.patient_id WHERE j.status='pending' AND j.updated_at <= ?
               ORDER BY j.updated_at LIMIT 1""", (quiet_before,),
        ).fetchone()
    if job is None:
        return
    try:
        rows = _run(store, job["patient_id"], job["source"], job["presentation_time"])
    except Exception:
        logger.exception("Local MI scoring failed")
        with store.bulk_write() as conn:
            conn.execute("UPDATE score_jobs SET status='failed' WHERE patient_id=? AND revision=?",
                         (job["patient_id"], job["revision"]))
        return
    with store.bulk_write() as conn:
        updated = conn.execute(
            "UPDATE score_jobs SET status='ready' WHERE patient_id=? AND revision=? AND status='pending'",
            (job["patient_id"], job["revision"]),
        )
        if updated.rowcount:
            store.save_predictions(conn, rows)
            store.recompute_flags(conn, patient_id=job["patient_id"])


async def worker(store: CaseStore) -> None:
    while True:
        await asyncio.sleep(2)
        try:
            await asyncio.to_thread(run_pending, store)
        except Exception:
            logger.exception("Score queue worker could not read or publish a job")
