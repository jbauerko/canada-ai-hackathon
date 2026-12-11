"""Stage 1 scoring. One entry point for the API, two engines:

- second_look.SecondLookScorer: the trained Second Look artifacts in
  backend/model/models/<SCORING_MODEL>/ (default "embedding"), scored by the
  kit's own code. Used whenever its artifacts and dependencies load.
- service (manifest layer): manifest-described models exported with
  scripts/export_stage1.py, else the hand-tuned mock. Fallback only.

Set SCORING_MODEL=mock to force the fallback (e.g. without xgboost/sklearn).
"""
from __future__ import annotations

import logging
import threading

from .. import config
from ..observations import BY_KEY as OBS_BY_KEY
from ..schemas import (
    EcgReading,
    MissingInput,
    ModelInfo,
    Observation,
    PatientCase,
    RiskAssessment,
    WhatIfRequest,
    utcnow,
)
from . import service

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_engine = None  # SecondLookScorer | None (None = manifest service)
_loaded = False


def _load_engine():
    choice = config.SCORING_MODEL
    if choice == "mock":
        return None
    try:
        from .second_look import SecondLookScorer

        return SecondLookScorer(choice)
    except Exception as e:  # missing artifacts or deps: degrade, never crash the API
        logger.warning("Second Look model %r unavailable (%s); using the manifest/mock scorer", choice, e)
        return None


def engine():
    global _engine, _loaded
    with _lock:
        if not _loaded:
            _engine, _loaded = _load_engine(), True
        return _engine


def reload_model() -> None:
    global _engine, _loaded
    with _lock:
        _engine, _loaded = _load_engine(), True
        if _engine is None:
            service.reload_model()


def assess(case: PatientCase, overrides: dict[str, float | None] | None = None) -> RiskAssessment:
    e = engine()
    if e is not None:
        return e.assess(case)
    return service.assess(case, overrides)


def missing_inputs(case: PatientCase) -> list[MissingInput]:
    e = engine()
    return e.missing_inputs(case) if e is not None else service.missing_inputs(case)


def model_info() -> ModelInfo:
    e = engine()
    return e.info() if e is not None else service.model_info()


def what_if(case: PatientCase, body: WhatIfRequest) -> RiskAssessment:
    """Re-score a hypothetical copy of the case; the stored case is unchanged."""
    hypo = case.model_copy(deep=True)
    now = utcnow()
    for o in body.observations:
        d = OBS_BY_KEY[o.key]
        hypo.observations.append(Observation(
            key=d.key, label=d.label, group=d.group, unit=d.unit, value=o.value,
            quote="(what-if)", entry_id="what-if", time_hours=o.time_hours, recorded_at=now))
    if body.ecg is not None:
        hypo.encounter.ecgs.append(EcgReading(entry_id="what-if", quote="(what-if)",
                                              **body.ecg.model_dump()))
    e = engine()
    if e is not None:
        return e.assess(hypo, as_of_hours=body.as_of_hours)
    return service.assess(hypo, body.overrides)
