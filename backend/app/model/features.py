"""Patient case -> model input row, driven entirely by the manifest.

Two steps per feature:
  1. resolve: case + source + agg -> raw value (float, or None when unknown)
  2. encode:  raw -> transforms -> model value; unknown -> impute (or NaN)

Raw overrides (keyed by feature name, raw units) let what-if and the
missing-input analysis re-score a case without touching it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..observations import BY_KEY as OBS_BY_KEY
from ..schemas import RISK_FACTOR_LABELS, Observation, PatientCase
from .manifest import FeatureSpec, Manifest

_MISSING = object()  # override sentinel: "no override for this feature"


@dataclass
class Row:
    raw: list[float | None]  # resolved raw values (None = unknown)
    known: list[bool]  # per feature: value came from the case (or an override)
    x: np.ndarray  # encoded model input, shape (n_features,)


# ---------- resolve ----------

def _ordered_obs(case: PatientCase, key: str) -> list[Observation]:
    entry_index = {e.entry_id: i for i, e in enumerate(case.entries)}
    matches = [(i, o) for i, o in enumerate(case.observations) if o.key == key]
    matches.sort(key=lambda t: (entry_index.get(t[1].entry_id, 0),
                                t[1].time_hours or 0.0, t[0]))
    return [o for _, o in matches]


def _aggregate(values: list[float], agg: str) -> float | None:
    if not values:
        return None
    if agg == "first":
        return values[0]
    if agg == "last":
        return values[-1]
    if agg == "max":
        return max(values)
    if agg == "min":
        return min(values)
    if agg == "mean":
        return sum(values) / len(values)
    if agg == "count":
        return float(len(values))
    if agg == "any":
        return 1.0 if any(v > 0 for v in values) else 0.0
    if agg == "delta":
        return values[-1] - values[0] if len(values) >= 2 else None
    if agg == "delta_pct":
        if len(values) < 2 or values[0] == 0:
            return None
        return (values[-1] - values[0]) / abs(values[0]) * 100.0
    raise ValueError(f"unknown agg {agg!r}")


def _resolve_one(case: PatientCase, source: str, agg: str) -> float | None:
    if source == "profile.age":
        return float(case.profile.age) if case.profile.age is not None else None
    if source in ("profile.male", "profile.female"):
        if case.profile.sex is None:
            return None
        return 1.0 if case.profile.sex == source.split(".")[1] else 0.0
    kind, _, key = source.partition(".")
    if kind == "factor":
        if key == "age_over_65" and case.profile.age is not None:
            return 1.0 if case.profile.age > 65 else 0.0  # derivable, never unknown
        factor = next((f for f in case.risk_factors if f.key == key), None)
        if factor is None:
            return None
        if factor.present:
            return 1.0
        return 0.0 if factor.quote is not None else None  # denial vs unmentioned
    if kind == "obs":
        values = [float(o.value) for o in _ordered_obs(case, key)]
        if agg == "count":
            return float(len(values))  # zero measurements is a known count
        return _aggregate(values, agg)
    raise ValueError(f"unresolvable source {source!r}")


def resolve(case: PatientCase, spec: FeatureSpec) -> float | None:
    source = spec.base_source
    if source.startswith("const:"):
        return float(source.split(":", 1)[1])
    value = None
    for alt in source.split("|"):
        value = _resolve_one(case, alt.strip(), spec.agg)
        if value is not None:
            break
    if spec.source.startswith("missing:"):
        return 1.0 if value is None else 0.0
    return value


# ---------- encode ----------

def apply_transforms(value: float, transforms: list[str]) -> float:
    for t in transforms:
        op, _, arg = t.partition(":")
        args = [float(a) for a in arg.split(":")] if arg else []
        if op == "log":
            value = math.log(max(value, 1e-9))
        elif op == "log1p":
            value = math.log1p(max(value, -1 + 1e-9))
        elif op == "log10":
            value = math.log10(max(value, 1e-9))
        elif op == "sqrt":
            value = math.sqrt(max(value, 0.0))
        elif op == "sub":
            value -= args[0]
        elif op == "add":
            value += args[0]
        elif op == "mul":
            value *= args[0]
        elif op == "div":
            value /= args[0]
        elif op == "clip":
            value = min(max(value, args[0]), args[1])
        elif op == "gt":
            value = 1.0 if value > args[0] else 0.0
        elif op == "ge":
            value = 1.0 if value >= args[0] else 0.0
        elif op == "lt":
            value = 1.0 if value < args[0] else 0.0
        elif op == "le":
            value = 1.0 if value <= args[0] else 0.0
        else:
            raise ValueError(f"unknown transform {t!r}")
    return value


def encode(spec: FeatureSpec, raw: float | None) -> float:
    if raw is None:
        if spec.native_missing or spec.impute is None:
            return math.nan
        raw = spec.impute
    return apply_transforms(raw, spec.transforms)


def build_row(
    case: PatientCase, manifest: Manifest, overrides: dict[str, float | None] | None = None
) -> Row:
    overrides = overrides or {}
    raw: list[float | None] = []
    known: list[bool] = []
    for spec in manifest.features:
        value = overrides.get(spec.name, _MISSING)
        if value is _MISSING:
            value = resolve(case, spec)
        raw.append(value)  # type: ignore[arg-type]
        known.append(value is not None)
    # Missing-indicator features follow their underlying source when that
    # source was overridden (what-if / missing-input analysis).
    by_name = {s.name: i for i, s in enumerate(manifest.features)}
    for i, spec in enumerate(manifest.features):
        if spec.source.startswith("missing:") and spec.name not in overrides:
            siblings = [by_name[s.name] for s in manifest.features
                        if s.source == spec.base_source and s.name in overrides]
            if siblings:
                raw[i] = 0.0 if all(raw[j] is not None for j in siblings) else 1.0
    x = np.array([encode(s, r) for s, r in zip(manifest.features, raw)], dtype=float)
    return Row(raw=raw, known=known, x=x)


# ---------- distributions of unknown inputs ----------

def input_dist(spec: FeatureSpec) -> tuple[np.ndarray, np.ndarray] | None:
    """Inverse-CDF points (quantiles, raw values) for an unknown input, or
    None when the manifest gives no distribution (input stays at impute)."""
    if spec.is_indicator:
        return None
    if spec.impute_dist:
        q, v = zip(*spec.impute_dist)
        return np.array(q, dtype=float), np.array(v, dtype=float)
    if spec.impute_range is None:
        return None
    lo, hi = spec.impute_range
    mid = spec.impute
    if (lo, hi) == (0.0, 1.0) and mid is not None and 0.0 <= mid <= 1.0:
        cut = 1.0 - mid  # binary: Bernoulli(prevalence = impute)
        return np.array([0.0, cut, cut, 1.0]), np.array([0.0, 0.0, 1.0, 1.0])
    if mid is None or not lo <= mid <= hi:
        mid = (lo + hi) / 2
    return np.array([0.0, 0.5, 1.0]), np.array([lo, mid, hi])


def sample_input(spec: FeatureSpec, u: np.ndarray) -> np.ndarray | None:
    """Raw values at quantile levels u (uniform draws or a fixed grid)."""
    dist = input_dist(spec)
    if dist is None:
        return None
    return np.interp(u, *dist)


# ---------- labels / grouping ----------

def source_label(source: str) -> str:
    source = source.removeprefix("missing:")
    first = source.split("|")[0].strip()
    if first == "profile.age":
        return "Age"
    if first == "profile.male":
        return "Male sex"
    if first == "profile.female":
        return "Female sex"
    kind, _, key = first.partition(".")
    if kind == "factor":
        return RISK_FACTOR_LABELS.get(key, key)
    if kind == "obs" and key in OBS_BY_KEY:
        return OBS_BY_KEY[key].label
    return source


def source_group(source: str) -> str:
    first = source.removeprefix("missing:").split("|")[0].strip()
    if first.startswith("profile."):
        return "demographic"
    if first.startswith("factor."):
        return "history"
    kind, _, key = first.partition(".")
    if kind == "obs" and key in OBS_BY_KEY:
        return OBS_BY_KEY[key].group
    return "other"


_AGG_SUFFIX = {"first": "", "last": " (latest)", "max": " (peak)", "min": " (lowest)",
               "mean": " (mean)", "delta": " (change)", "delta_pct": " (% change)",
               "count": " (count)", "any": ""}


def feature_label(spec: FeatureSpec) -> str:
    if spec.label:
        return spec.label
    base = source_label(spec.source)
    if spec.source.startswith("missing:"):
        return f"{base} not measured"
    if spec.source.startswith("obs."):
        return base + _AGG_SUFFIX.get(spec.agg, "")
    return base


def is_boolean_source(spec: FeatureSpec) -> bool:
    first = spec.base_source.split("|")[0].strip()
    if first.startswith("factor.") or first in ("profile.male", "profile.female"):
        return True
    kind, _, key = first.partition(".")
    return kind == "obs" and key in OBS_BY_KEY and OBS_BY_KEY[key].kind == "boolean" \
        and spec.agg not in ("count",)
