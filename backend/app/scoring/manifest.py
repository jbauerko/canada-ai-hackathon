"""Model manifest: the one file that describes an exported Stage 1 model.

A manifest says, for every model input column, where its value comes from in
a patient case and what to do when that value is unknown. The adapters in
adapters.py only see a numeric matrix in manifest feature order, so swapping
the mock for the real model is a manifest + artifact drop-in.

Feature sources (raw values are always float or None = unknown):
  profile.age                 years
  profile.male / profile.female   1.0 / 0.0 (None when sex unknown)
  factor.<risk_factor_key>    1.0 present, 0.0 explicitly denied, None unmentioned
  obs.<observation_key>       measurement in canonical SI units (app/observations.py),
                              reduced across serial values by `agg`; booleans -> 1.0/0.0
  a|b|c                       alternatives: first source with a known value
                              (e.g. "obs.hs_troponin_i|obs.troponin")
  missing:<source>            1.0 when <source> is unknown else 0.0 (never imputed)
  const:<number>              fixed value

`impute`, `impute_range` and `impute_dist` are in RAW units (before
`transforms`). impute is the value the model sees when the input is unknown
(the training imputer's statistic). impute_dist is the input's training
distribution as [quantile, value] pairs (inverse CDF; a binary input with
prevalence q is [[0,0],[1-q,0],[1-q,1],[1,1]]); it drives the uncertainty
interval and the "which missing input matters most" analysis. Without it,
impute_range [lo, hi] is used as [[0,lo],[0.5,impute],[1,hi]] (binary [0,1]
ranges use impute as the prevalence). `native_missing: true` passes NaN instead (XGBoost/LightGBM trained
on NaNs).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ..observations import BY_KEY as OBS_BY_KEY
from ..schemas import RISK_FACTOR_LABELS

Agg = Literal["first", "last", "max", "min", "mean", "delta", "delta_pct", "count", "any"]
Format = Literal["logistic_json", "xgboost_json", "lightgbm_txt", "sklearn_joblib", "onnx"]

PROFILE_SOURCES = ("profile.age", "profile.male", "profile.female")
TRANSFORM_OPS = ("log", "log1p", "log10", "sqrt", "sub", "add", "mul", "div",
                 "clip", "gt", "ge", "lt", "le")


class FeatureSpec(BaseModel):
    name: str  # the model's input column name, in model order
    label: str | None = None  # display label; derived from the source when null
    source: str
    agg: Agg = "first"
    transforms: list[str] = Field(default_factory=list)  # e.g. ["log1p"], ["clip:0:5000"]
    impute: float | None = None
    impute_range: tuple[float, float] | None = None
    impute_dist: list[tuple[float, float]] | None = None  # [[quantile, value], ...]
    native_missing: bool = False

    @property
    def is_indicator(self) -> bool:
        return self.source.startswith("missing:") or self.source.startswith("const:")

    @property
    def base_source(self) -> str:
        """The underlying source this feature reports on (strips missing:)."""
        return self.source.removeprefix("missing:")


class LogisticWeights(BaseModel):
    intercept: float
    coefficients: dict[str, float]  # feature name -> log-odds weight (scaled space)
    scaler_mean: dict[str, float] | None = None  # StandardScaler.mean_ per feature
    scaler_scale: dict[str, float] | None = None  # StandardScaler.scale_ per feature


class Calibration(BaseModel):
    method: Literal["platt", "isotonic"]
    a: float = 1.0  # platt: p = sigmoid(a * logit(p_model) + b)
    b: float = 0.0
    x: list[float] = Field(default_factory=list)  # isotonic: p_model breakpoints
    y: list[float] = Field(default_factory=list)  # isotonic: calibrated values


class Uncertainty(BaseModel):
    # Residual model uncertainty on the log-odds scale, added on top of the
    # spread from unknown inputs. Estimate it in HDN (e.g. bootstrap SD of
    # predicted log-odds on validation) or keep the conservative default.
    base_se_logit: float = 0.3
    samples: int = 256
    seed: int = 0


class Manifest(BaseModel):
    schema_version: int = 1
    name: str  # shown as the model badge; "mock" marks the placeholder
    format: Format
    artifact: str | None = None  # file next to the manifest (not needed for inline logistic)
    logistic: LogisticWeights | None = None  # inline weights for logistic_json
    features: list[FeatureSpec]
    calibration: Calibration | None = None
    uncertainty: Uncertainty = Field(default_factory=Uncertainty)
    threshold: float | None = None  # screening threshold chosen in Stage 1
    metrics: dict[str, float] = Field(default_factory=dict)  # e.g. {"val_auroc": 0.88}
    description: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "Manifest":
        names = [f.name for f in self.features]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"duplicate feature names: {sorted(dupes)}")
        problems: list[str] = []
        for f in self.features:
            problems.extend(f"{f.name}: {p}" for p in _source_problems(f.source))
            for t in f.transforms:
                if t.split(":", 1)[0] not in TRANSFORM_OPS:
                    problems.append(f"{f.name}: unknown transform {t!r}")
            if not f.is_indicator and f.impute is None and not f.native_missing:
                problems.append(f"{f.name}: needs impute (or native_missing: true)")
            if f.impute_dist is not None:
                qs = [q for q, _ in f.impute_dist]
                if len(qs) < 2 or qs != sorted(qs) or qs[0] < 0 or qs[-1] > 1:
                    problems.append(f"{f.name}: impute_dist quantiles must rise within [0, 1]")
        if self.format == "logistic_json":
            if self.logistic is None:
                problems.append("logistic_json needs a 'logistic' block")
            else:
                missing = [n for n in names if n not in self.logistic.coefficients]
                if missing:
                    problems.append(f"logistic coefficients missing for {missing}")
        elif not self.artifact:
            problems.append(f"format {self.format} needs an 'artifact' file")
        if problems:
            raise ValueError("invalid model manifest:\n  " + "\n  ".join(problems))
        return self


def _source_problems(source: str) -> list[str]:
    source = source.removeprefix("missing:")
    if source.startswith("const:"):
        try:
            float(source.split(":", 1)[1])
            return []
        except ValueError:
            return [f"bad constant {source!r}"]
    problems = []
    for alt in source.split("|"):
        alt = alt.strip()
        if alt in PROFILE_SOURCES:
            continue
        kind, _, key = alt.partition(".")
        if kind == "factor" and key in RISK_FACTOR_LABELS:
            continue
        if kind == "obs" and key in OBS_BY_KEY:
            continue
        problems.append(
            f"unknown source {alt!r} (use profile.age|male|female, factor.<key>, "
            "obs.<key>; add new observation keys in app/observations.py)"
        )
    return problems


def load_manifest(path: Path) -> Manifest:
    return Manifest.model_validate(json.loads(path.read_text(encoding="utf-8")))
