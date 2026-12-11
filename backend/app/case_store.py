"""In-memory patient case store: create/get/append + extraction merge.

Merge rules (newest evidence wins, silence never negates):
- Profile fields given explicitly (request body) stay authoritative;
  extracted values only fill still-null fields.
- A factor record carries evidence only when it has a verbatim quote.
  present=true without a quote is discarded (provenance guarantee);
  present=false with a quote is an explicit negation and overwrites;
  present=false without a quote means "not mentioned here" and is a no-op.
- Untouched factors keep their updated_at; overwritten ones get a new one.
- Observations (vitals/labs/ECG/symptoms) accumulate: serial values are
  data, not conflicts. An exact repeat (same key, value, timing and quote)
  is skipped so re-submitting a note does not double-count it.
"""
from __future__ import annotations

import threading
import uuid

from .schemas import (
    Encounter,
    Entry,
    Extraction,
    Observation,
    PatientCase,
    PatientProfile,
    RISK_FACTOR_LABELS,
    RiskAssessment,
    RiskFactor,
    utcnow,
)


class CaseStore:
    """Dict + lock; swap for SQLite later if needed."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cases: dict[str, PatientCase] = {}

    def create(self, profile: PatientProfile, intake: Entry) -> PatientCase:
        case = PatientCase(
            case_id=uuid.uuid4().hex,
            profile=profile,
            risk_factors=[
                RiskFactor(key=key, label=label, present=False, updated_at=utcnow())
                for key, label in RISK_FACTOR_LABELS.items()
            ],
            entries=[intake],
        )
        with self._lock:
            self._cases[case.case_id] = case
        return case

    def get(self, case_id: str) -> PatientCase | None:
        with self._lock:
            return self._cases.get(case_id)

    def append_entry(self, case_id: str, entry: Entry) -> None:
        with self._lock:
            self._cases[case_id].entries.append(entry)  # KeyError if unknown

    def merge_extraction(self, case_id: str, extraction: Extraction) -> None:
        with self._lock:
            case = self._cases[case_id]  # KeyError if unknown
            for field in ("name", "age", "sex"):
                if getattr(case.profile, field) is None:
                    setattr(case.profile, field, getattr(extraction, field))
            incoming = {rec.key: rec for rec in extraction.risk_factors}
            for factor in case.risk_factors:
                rec = incoming.get(factor.key)
                if rec is None or rec.quote is None:
                    continue  # not mentioned (or positive without a quote)
                factor.present = rec.present
                factor.value = rec.value
                factor.quote = rec.quote
                factor.updated_at = utcnow()

    def append_observations(self, case_id: str, observations: list[Observation]) -> None:
        with self._lock:
            case = self._cases[case_id]  # KeyError if unknown
            seen = {(o.key, o.value, o.time_hours, o.quote) for o in case.observations}
            for o in observations:
                sig = (o.key, o.value, o.time_hours, o.quote)
                if sig not in seen:
                    case.observations.append(o)
                    seen.add(sig)

    def merge_encounter(self, case_id: str, new: Encounter) -> None:
        """Encounter items accumulate across entries; exact repeats are skipped
        and a comorbidity / admission reason is recorded once."""
        with self._lock:
            enc = self._cases[case_id].encounter  # KeyError if unknown
            texts = {c.text for c in enc.complaints}
            enc.complaints += [c for c in new.complaints if c.text not in texts]
            for field in ("comorbidities", "admission_reasons"):
                have = {i.value for i in getattr(enc, field)}
                getattr(enc, field).extend(i for i in getattr(new, field) if i.value not in have)
            sig = lambda e: e.model_dump(exclude={"entry_id"})  # noqa: E731
            have_ecg = [sig(e) for e in enc.ecgs]
            enc.ecgs += [e for e in new.ecgs if sig(e) not in have_ecg]
            have_img = {(i.value, i.quote) for i in enc.imaging}
            enc.imaging += [i for i in new.imaging if (i.value, i.quote) not in have_img]

    def set_entry_language(self, case_id: str, entry_id: str, language: str | None) -> None:
        with self._lock:
            for entry in self._cases[case_id].entries:  # KeyError if unknown
                if entry.entry_id == entry_id:
                    entry.language = language
                    break

    def set_risk(self, case_id: str, risk: RiskAssessment) -> None:
        with self._lock:
            self._cases[case_id].risk = risk  # KeyError if unknown
