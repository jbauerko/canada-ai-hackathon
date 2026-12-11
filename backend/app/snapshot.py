"""Reconstruct a patient as they stood `hours` after presentation: the data then known and each model's prediction.

The visibility rules are the ones the models score with (suite.frame): a vital, ECG or imaging order counts once its
time has been reached, and a lab counts once it is both collected AND resulted. A lab collected but not yet resulted is
shown as pending with no value, so scrubbing never reveals a result before it existed. Complaint, admission reasons and
comorbidities are known at presentation.

Predictions are precomputed on a grid of cutoffs (scripts/score_patients.py). A requested time is snapped DOWN to the
latest grid stop, and the data uses the snapped time too, so what is shown and what was scored always describe the same
moment.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import flags
from .driver_evidence import group_sources, group_values
from .hdn_schema import ECG_COLUMNS, RawRecord
from .schemas import (
    ModelPrediction,
    Snapshot,
    SnapshotEcg,
    SnapshotImaging,
    SnapshotLab,
    SnapshotVitals,
)

WINDOW_HOURS = 6.0
DEFAULT_GRID = tuple(h / 4 for h in range(25))  # used when a patient has no stored predictions
EPS = 1e-9


class NoRecord(LookupError):
    """The patient has no time-resolved structured record (for example, one created from a free-text note)."""


def _parse(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def snap(hours: float, grid: tuple[float, ...] | list[float]) -> float:
    """The latest grid stop at or before `hours` (the first stop when `hours` precedes the grid)."""
    stops = sorted(grid)
    return max((s for s in stops if s <= hours + EPS), default=stops[0])


def cutoff_grid(predictions: list[ModelPrediction]) -> list[float]:
    return sorted({p.cutoff_hours for p in predictions}) or list(DEFAULT_GRID)


def load_record(store, case_id: str) -> tuple[str | None, RawRecord] | None:
    """The patient's complaint and raw record read back from the database, or None for an unknown patient. A patient
    with no presentation time has an empty record (presentation_time None)."""
    with store._conn() as conn:
        p = conn.execute("SELECT presenting_complaint, presentation_time FROM patients WHERE id = ?", (case_id,)).fetchone()
        if p is None:
            return None
        raw = RawRecord(presentation_time=p["presentation_time"])
        raw.comorbidities = [r[0] for r in conn.execute(
            "SELECT comorbidity FROM comorbidities WHERE patient_id = ? ORDER BY comorbidity", (case_id,))]
        raw.admission_reasons = [r[0] for r in conn.execute(
            "SELECT admission_reason FROM admission_reasons WHERE patient_id = ? ORDER BY admission_reason", (case_id,))]
        raw.ecgs = [(r["performed_date_time"], {c: r[c] for c in ECG_COLUMNS if r[c] is not None}) for r in conn.execute(
            "SELECT * FROM ecg WHERE patient_id = ? ORDER BY performed_date_time, id", (case_id,))]
        raw.vitals = [(r["measurement_time"], r["vital_type"], r["value"], r["unit"]) for r in conn.execute(
            "SELECT * FROM vitals WHERE patient_id = ? ORDER BY measurement_time, id", (case_id,))]
        raw.labs = [(r["lab_id"], r["test_name"], r["value"], r["unit"], r["collection_time"], r["result_available_time"])
                    for r in conn.execute("SELECT * FROM labs WHERE patient_id = ? ORDER BY collection_time, id", (case_id,))]
        raw.imaging = [(r["order_id"], r["modality"], r["order_time"]) for r in conn.execute(
            "SELECT * FROM imaging WHERE patient_id = ? ORDER BY order_time, id", (case_id,))]
        return p["presenting_complaint"], raw


def reconstruct(case_id: str, complaint: str | None, raw: RawRecord, predictions: list[ModelPrediction],
                hours: float, *, carry_score: Snapshot | None = None) -> Snapshot:
    """The snapshot at `hours`. `predictions` are all the patient's stored predictions (any models, any cutoffs)."""
    if raw.presentation_time is None:
        raise NoRecord(case_id)
    start = _parse(raw.presentation_time)
    grid = cutoff_grid(predictions)
    at = hours if carry_score is not None else snap(min(max(hours, 0.0), WINDOW_HOURS), grid)
    offset = lambda stamp: (_parse(stamp) - start).total_seconds() / 3600
    seen = lambda stamp: 0 <= offset(stamp) <= at + EPS

    vitals: dict[float, dict[str, float]] = {}
    for when, kind, value, _unit in raw.vitals:
        if seen(when):
            vitals.setdefault(round(offset(when), 4), {})[kind] = value
    labs = []
    for _id, test, value, unit, collected, resulted in raw.labs:
        if not seen(collected):
            continue
        done = offset(resulted) <= at + EPS
        labs.append(SnapshotLab(test_name=test, unit=unit, collected_hours=round(offset(collected), 4),
                                resulted_hours=round(offset(resulted), 4), status="resulted" if done else "pending",
                                value=value if done else None))
    here = carry_score.predictions if carry_score is not None else [
        p for p in predictions if abs(p.cutoff_hours - at) < EPS
    ]
    by_model = {p.model: p.probability for p in here}
    snapshot = Snapshot(
        case_id=case_id, hours=at, requested_hours=hours, cutoffs=grid, presentation_time=raw.presentation_time,
        as_of_time=(start + timedelta(hours=at)).strftime("%Y-%m-%dT%H:%M:%SZ"), complaint=complaint,
        admission_reasons=list(raw.admission_reasons), comorbidities=list(raw.comorbidities),
        vitals=[SnapshotVitals(hours=t, values=v) for t, v in sorted(vitals.items())],
        labs=sorted(labs, key=lambda lab: (lab.collected_hours, lab.test_name)),
        ecgs=[SnapshotEcg(hours=round(offset(when), 4), findings=fields) for when, fields in raw.ecgs if seen(when)],
        imaging=[SnapshotImaging(order_id=i, modality=m, hours=round(offset(when), 4)) for i, m, when in raw.imaging
                 if seen(when)],
        predictions=here,
        decision=flags.decide(by_model[flags.EMBEDDING]) if flags.EMBEDDING in by_model else None,
        narrow_decision=flags.decide(by_model[flags.NARROW]) if flags.NARROW in by_model else None,
        disagreement=(flags.compare(by_model[flags.EMBEDDING], by_model[flags.NARROW])
                      if flags.EMBEDDING in by_model and flags.NARROW in by_model else None),
    )
    snapshot.driver_values = carry_score.driver_values if carry_score is not None else group_values(snapshot)
    snapshot.driver_sources = carry_score.driver_sources if carry_score is not None else group_sources(snapshot)
    return snapshot


def simulation_frames(case_id: str, complaint: str | None, raw: RawRecord,
                      predictions: list[ModelPrediction]) -> list[Snapshot]:
    if raw.presentation_time is None:
        raise NoRecord(case_id)
    frames = [reconstruct(case_id, complaint, raw, predictions, hour) for hour in cutoff_grid(predictions)]
    last = frames[-1]
    start = _parse(raw.presentation_time)
    timestamps = {when for when, *_ in raw.vitals} | {when for when, _ in raw.ecgs}
    timestamps |= {when for lab in raw.labs for when in lab[-2:]}
    timestamps |= {when for _, _, when in raw.imaging}
    for when in sorted(timestamps):
        hour = (_parse(when) - start).total_seconds() / 3600
        if hour > last.hours + EPS:
            frames.append(reconstruct(case_id, complaint, raw, predictions, hour, carry_score=last))
    return frames
