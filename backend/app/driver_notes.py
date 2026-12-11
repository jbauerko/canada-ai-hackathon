"""Compatibility endpoint for recorded evidence beside driver labels."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .driver_evidence import evidence_text as _evidence_text
from .schemas import DriverNote, DriverNoteRequest, DriverNoteResponse, PatientCase, Snapshot
from .snapshot import WINDOW_HOURS, load_record, reconstruct

if TYPE_CHECKING:
    from .case_store import CaseStore


def evidence_text(feature: str, case: PatientCase, snap: Snapshot | None) -> str | None:
    return _evidence_text(feature, case.profile, snap)


def give(store: CaseStore, case: PatientCase, request: DriverNoteRequest) -> DriverNoteResponse:
    snap = None
    loaded = load_record(store, case.case_id)
    if loaded is not None:
        complaint, raw = loaded
        if raw.presentation_time is not None:
            predictions = store.get_predictions(case.case_id) or []
            hours = request.hours if request.hours is not None else WINDOW_HOURS
            snap = reconstruct(case.case_id, complaint, raw, predictions, hours)
    return DriverNoteResponse(notes=[
        DriverNote(feature=driver.feature, note=str(driver.value) if driver.value is not None
                   else evidence_text(driver.feature, case, snap) or "")
        for driver in request.drivers
    ])
