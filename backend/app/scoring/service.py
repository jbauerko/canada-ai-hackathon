"""Model service: load the manifest-described model once and score cases.

Lookup order for the manifest (first that exists wins):
  1. EXPORTED_MODEL_PATH (env; relative paths resolve against backend/)
  2. backend/models/stage1/manifest.json   <- a manifest-format export (export_stage1.py)
  3. app/scoring/mock_manifest.json        <- hand-tuned placeholder
(The Second Look kit in backend/model/ is served by second_look.py instead.)

Outputs:
- score: calibrated probability at the imputed point estimate
- drivers: signed log-odds contributions (exact for logistic/tree models,
  occlusion otherwise), |contribution| desc
- ci_lower/ci_upper: 95% interval from Monte Carlo over the unknown inputs'
  impute_range plus residual model noise (uncertainty.base_se_logit)
- imputed_fields: model features whose input was unknown
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import config
from ..schemas import (
    Driver,
    MissingInput,
    ModelFeature,
    ModelInfo,
    PatientCase,
    RiskAssessment,
    utcnow,
)
from . import features as F
from .adapters import Adapter, load_adapter
from .manifest import Manifest, load_manifest

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
STAGE1_MANIFEST = BACKEND_DIR / "models" / "stage1" / "manifest.json"
MOCK_MANIFEST = Path(__file__).resolve().parent / "mock_manifest.json"
VOI_QUANTILES = np.array([0.05, 0.25, 0.5, 0.75, 0.95])  # plausible values of an unknown input


@dataclass
class LoadedModel:
    manifest: Manifest
    adapter: Adapter
    path: Path

    @property
    def is_mock(self) -> bool:
        return self.manifest.name == "mock"


_lock = threading.Lock()
_loaded: LoadedModel | None = None


def _candidates() -> list[Path]:
    paths = []
    if config.EXPORTED_MODEL_PATH:
        p = Path(config.EXPORTED_MODEL_PATH)
        paths.append(p if p.is_absolute() else (BACKEND_DIR / p).resolve())
    paths += [STAGE1_MANIFEST, MOCK_MANIFEST]
    return paths


def load(path: Path | None = None) -> LoadedModel:
    """Load a specific manifest, or the first existing candidate."""
    if path is None:
        candidates = _candidates()
        if config.EXPORTED_MODEL_PATH and not candidates[0].is_file():
            logger.warning("EXPORTED_MODEL_PATH=%s not found; falling back", candidates[0])
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            raise FileNotFoundError("no model manifest found (looked in %s)" % _candidates())
    manifest = load_manifest(path)
    adapter = load_adapter(manifest, path.parent)
    logger.info("Loaded model %r (%s) from %s", manifest.name, manifest.format, path)
    return LoadedModel(manifest=manifest, adapter=adapter, path=path)


def get_model() -> LoadedModel:
    global _loaded
    with _lock:
        if _loaded is None:
            _loaded = load()
        return _loaded


def reload_model() -> LoadedModel:
    global _loaded
    with _lock:
        _loaded = load()
        return _loaded


# ---------- scoring ----------

def _sigmoid(z: np.ndarray | float):
    return 1.0 / (1.0 + np.exp(-np.asarray(z, dtype=float)))


def _calibrated(m: LoadedModel, logits: np.ndarray) -> np.ndarray:
    p = _sigmoid(logits)
    cal = m.manifest.calibration
    if cal is None:
        return p
    if cal.method == "platt":
        return _sigmoid(cal.a * logits + cal.b)
    return np.interp(p, cal.x, cal.y)


def _contributions(m: LoadedModel, row: F.Row) -> np.ndarray:
    exact = m.adapter.contributions(row.x[None, :])
    if exact is not None:
        return np.asarray(exact)[0]
    # Occlusion: each known input replaced by its unknown-encoding.
    base = m.adapter.predict_logit(row.x[None, :])[0]
    out = np.zeros(len(row.x))
    known_idx = [i for i, k in enumerate(row.known)
                 if k and not m.manifest.features[i].is_indicator]
    if known_idx:
        batch = np.repeat(row.x[None, :], len(known_idx), axis=0)
        for r, i in enumerate(known_idx):
            batch[r, i] = F.encode(m.manifest.features[i], None)
        out[known_idx] = base - m.adapter.predict_logit(batch)
    return out


def _display_value(spec, raw: float | None) -> float | bool | None:
    if raw is None:
        return None
    if F.is_boolean_source(spec) or spec.source.startswith("missing:"):
        return bool(raw)
    return round(float(raw), 3)


def _interval(m: LoadedModel, case: PatientCase, row: F.Row,
              overrides: dict[str, float | None]) -> tuple[float, float]:
    u = m.manifest.uncertainty
    rng = np.random.default_rng(u.seed)
    X = np.repeat(row.x[None, :], u.samples, axis=0)
    sampled: dict[str, np.ndarray] = {}
    for i, spec in enumerate(m.manifest.features):
        if row.known[i]:
            continue
        values = F.sample_input(spec, rng.uniform(0.0, 1.0, u.samples))
        if values is not None:
            sampled[spec.name] = values
    if sampled:
        # re-encode sampled raw values row by row (transforms + indicators)
        for s in range(u.samples):
            ov = dict(overrides)
            ov.update({name: float(vals[s]) for name, vals in sampled.items()})
            X[s] = F.build_row(case, m.manifest, ov).x
    logits = m.adapter.predict_logit(X) + rng.normal(0.0, u.base_se_logit, u.samples)
    p = _calibrated(m, logits)
    return float(np.percentile(p, 2.5)), float(np.percentile(p, 97.5))


def assess(case: PatientCase, overrides: dict[str, float | None] | None = None) -> RiskAssessment:
    m = get_model()
    overrides = overrides or {}
    row = F.build_row(case, m.manifest, overrides)
    logit = float(m.adapter.predict_logit(row.x[None, :])[0])
    score = float(_calibrated(m, np.array([logit]))[0])
    contribs = _contributions(m, row)

    drivers = []
    for i, spec in enumerate(m.manifest.features):
        c = float(contribs[i])
        if abs(c) < 1e-9:
            continue
        drivers.append(Driver(feature=spec.name, contribution=round(c, 4),
                              value=_display_value(spec, row.raw[i])))
    drivers.sort(key=lambda d: abs(d.contribution), reverse=True)

    imputed = [s.name for i, s in enumerate(m.manifest.features)
               if not row.known[i] and not s.is_indicator]
    lo, hi = _interval(m, case, row, overrides)
    return RiskAssessment(
        score=round(score, 4),
        ci_lower=round(min(lo, score), 4),
        ci_upper=round(max(hi, score), 4),
        drivers=drivers,
        imputed_fields=imputed,
        model=m.manifest.name,
        assessed_at=utcnow(),
        feature_labels={s.name: F.feature_label(s) for s in m.manifest.features},
        threshold=m.manifest.threshold,
    )


def missing_inputs(case: PatientCase) -> list[MissingInput]:
    """For each unknown source: the score range over its plausible values.
    Large swing = the test or history item most worth obtaining."""
    m = get_model()
    row = F.build_row(case, m.manifest)
    groups: dict[str, list[int]] = {}
    for i, spec in enumerate(m.manifest.features):
        if row.known[i] or F.input_dist(spec) is None:
            continue
        groups.setdefault(spec.source, []).append(i)

    out: list[MissingInput] = []
    for source, idx in groups.items():
        grids = {m.manifest.features[i].name: F.sample_input(m.manifest.features[i], VOI_QUANTILES)
                 for i in idx}
        batch = [F.build_row(case, m.manifest, {n: float(v[k]) for n, v in grids.items()}).x
                 for k in range(len(VOI_QUANTILES))]
        probs = _calibrated(m, m.adapter.predict_logit(np.array(batch)))
        low, high = float(probs.min()), float(probs.max())
        out.append(MissingInput(
            source=source,
            label=F.source_label(source),
            group=F.source_group(source),
            features=[m.manifest.features[i].name for i in idx],
            score_low=round(low, 4),
            score_high=round(high, 4),
            swing=round(high - low, 4),
        ))
    out.sort(key=lambda r: r.swing, reverse=True)
    return out


def model_info() -> ModelInfo:
    m = get_model()
    cal = m.manifest.calibration
    return ModelInfo(
        name=m.manifest.name,
        format=m.manifest.format,
        is_mock=m.is_mock,
        description=m.manifest.description,
        metrics=m.manifest.metrics,
        threshold=m.manifest.threshold,
        calibration=cal.method if cal else None,
        manifest_path=str(m.path),
        features=[ModelFeature(name=s.name, label=F.feature_label(s), source=s.source, agg=s.agg)
                  for s in m.manifest.features],
    )
