"""Export the trained Stage 1 model from Health Data Nexus for the Stage 2 app.

Copy this single file into the HDN Jupyter workspace (it imports nothing from
the app). It writes <out_dir>/manifest.json plus the model artifact, then
re-loads the exported files and checks they reproduce the in-memory model's
predictions. Only model weights and per-feature AGGREGATE statistics
(median, 5th..95th percentiles, prevalence of binary columns) are written: no
rows, no identifiers, no min/max, and nothing for columns with fewer than 20
non-null values.

In a notebook:

    from export_stage1 import suggest_sources, export_stage1, platt_from_validation

    # 1. Map every model column to where the app finds it. Review the TODOs.
    print(suggest_sources(X_train.columns))
    sources = {...}   # paste + fix the printed dict

    # 2. (optional) Platt recalibration fitted on the VALIDATION split
    cal = platt_from_validation(model.predict_proba(X_val)[:, 1], y_val)

    # 3. Export (X_train = the exact matrix the model was fit on, same columns/order)
    export_stage1(model, X_train, sources, out_dir="stage1_export",
                  name="stage1-xgb-v1", metrics={"val_auroc": 0.88},
                  threshold=None, calibration=cal,
                  fill_values=None)   # what your pipeline put in missing cells, if not NaN/median

Then download stage1_export/manifest.json and the model file, and place them
in backend/models/stage1/ in the repo. Locally:
    .venv/Scripts/python scripts/check_model.py
Full guide: docs/model-plugin.md.

Source strings (raw values in Canadian SI units):
  profile.age | profile.male | profile.female
  factor.<key>   one of FACTOR_KEYS below (1 present / 0 absent)
  obs.<key>      one of OBS_KEYS below; add "agg": first|last|max|min|mean|delta|delta_pct|count|any
  a|b            first available alternative, e.g. "obs.hs_troponin_i|obs.troponin"
  missing:<src>  1 when <src> is unknown (missingness-indicator columns)
  const:<x>      fixed value
A column may also map to a dict: {"source": ..., "agg": ..., "transforms": [...], "label": ...}.
transforms are applied to the raw value in order: log, log1p, log10, sqrt, sub:x, add:x,
mul:x, div:x, clip:lo:hi, gt:x, ge:x, lt:x, le:x (e.g. if you trained on log troponin).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

FACTOR_KEYS = (
    "smoking", "diabetes", "hypertension", "hyperlipidemia", "family_history_cad",
    "prior_mi", "obesity", "ckd", "age_over_65", "alcohol_use",
    "peripheral_arterial_disease", "heart_failure", "prior_stroke", "prior_revascularization",
)
OBS_KEYS = (
    "systolic_bp", "diastolic_bp", "heart_rate", "respiratory_rate", "temperature", "spo2",
    "weight", "bmi", "hs_troponin_i", "hs_troponin_t", "troponin", "ck", "ck_mb", "nt_probnp",
    "bnp", "hemoglobin", "wbc", "platelets", "inr", "sodium", "potassium", "chloride",
    "bicarbonate", "urea", "creatinine", "egfr", "glucose", "hba1c", "magnesium", "calcium",
    "albumin", "alt", "ast", "lactate", "total_cholesterol", "ldl", "hdl", "triglycerides",
    "ecg_st_elevation", "ecg_st_depression", "ecg_t_wave_inversion", "ecg_q_waves", "ecg_lbbb",
    "ecg_atrial_fibrillation", "chest_pain", "dyspnea", "diaphoresis", "nausea_vomiting", "syncope",
)
MIN_CELL = 20  # warn when a statistic rests on fewer non-null values than this
TROP = "obs.hs_troponin_i|obs.hs_troponin_t|obs.troponin"

# (keywords in the lower-cased column name, source); first match wins
_RULES = [
    (("trop",), TROP),
    (("nt_probnp", "ntprobnp", "nt-probnp", "probnp"), "obs.nt_probnp"),
    (("bnp",), "obs.bnp"),
    (("ck_mb", "ckmb"), "obs.ck_mb"),
    (("hba1c", "a1c"), "obs.hba1c"),
    (("egfr", "gfr"), "obs.egfr"),
    (("creat",), "obs.creatinine"),
    (("gluc",), "obs.glucose"),
    (("hemoglobin", "haemoglobin", "hgb"), "obs.hemoglobin"),
    (("wbc", "white", "leuk"), "obs.wbc"),
    (("platelet", "plt"), "obs.platelets"),
    (("sodium",), "obs.sodium"),
    (("potassium",), "obs.potassium"),
    (("chloride",), "obs.chloride"),
    (("bicarb", "hco3"), "obs.bicarbonate"),
    (("urea", "bun"), "obs.urea"),
    (("magnes",), "obs.magnesium"),
    (("calcium",), "obs.calcium"),
    (("albumin",), "obs.albumin"),
    (("alt", "alanine"), "obs.alt"),
    (("ast", "aspartate"), "obs.ast"),
    (("lactate",), "obs.lactate"),
    (("inr",), "obs.inr"),
    (("ldl",), "obs.ldl"),
    (("hdl",), "obs.hdl"),
    (("trig",), "obs.triglycerides"),
    (("cholest",), "obs.total_cholesterol"),
    (("sbp", "systolic"), "obs.systolic_bp"),
    (("dbp", "diastolic"), "obs.diastolic_bp"),
    (("heart_rate", "heartrate", "pulse", "hr"), "obs.heart_rate"),
    (("resp", "rr"), "obs.respiratory_rate"),
    (("temp",), "obs.temperature"),
    (("spo2", "o2sat", "o2_sat", "sat"), "obs.spo2"),
    (("weight",), "obs.weight"),
    (("bmi",), "obs.bmi"),
    (("ck",), "obs.ck"),
    (("st_elev", "stemi"), "obs.ecg_st_elevation"),
    (("st_dep",), "obs.ecg_st_depression"),
    (("t_wave", "twi"), "obs.ecg_t_wave_inversion"),
    (("chest_pain", "chestpain"), "obs.chest_pain"),
    (("dyspn", "sob"), "obs.dyspnea"),
    (("diaphor", "sweat"), "obs.diaphoresis"),
    (("syncop",), "obs.syncope"),
    (("female",), "profile.female"),
    (("sex", "gender", "male"), "profile.male"),
    (("age",), "profile.age"),
    (("diab", "dm"), "factor.diabetes"),
    (("hypertens", "htn"), "factor.hypertension"),
    (("lipid",), "factor.hyperlipidemia"),
    (("smok", "tobacco"), "factor.smoking"),
    (("ckd", "renal", "kidney"), "factor.ckd"),
    (("prior_mi", "old_mi", "previous_mi", "hx_mi"), "factor.prior_mi"),
    (("obes",), "factor.obesity"),
    (("alcohol", "etoh"), "factor.alcohol_use"),
    (("family",), "factor.family_history_cad"),
    (("pad", "pvd", "peripheral"), "factor.peripheral_arterial_disease"),
    (("chf", "heart_failure", "hf"), "factor.heart_failure"),
    (("stroke", "tia", "cerebro", "cva"), "factor.prior_stroke"),
    (("pci", "cabg", "revasc"), "factor.prior_revascularization"),
]


def _tokens(name: str) -> list[str]:
    import re
    return [t for t in re.split(r"[^a-z0-9]+", name.lower()) if t]


def _guess(col: str):
    low = col.lower()
    toks = _tokens(col)
    missing = any(t in ("missing", "na", "isna", "isnull", "measured") for t in toks)
    for keys, src in _RULES:
        # short keys (<=3 chars) must match a whole token; longer ones a substring
        if any((k in toks) if len(k) <= 3 else (k in low) for k in keys):
            spec: dict = {"source": f"missing:{src}" if missing else src}
            if src.startswith("obs.") and not missing:
                if any(t in toks for t in ("max", "peak", "highest")):
                    spec["agg"] = "max"
                elif any(t in toks for t in ("min", "lowest")):
                    spec["agg"] = "min"
                elif any(t in toks for t in ("last", "latest", "final")):
                    spec["agg"] = "last"
                elif any(t in toks for t in ("delta", "change", "diff")):
                    spec["agg"] = "delta"
                elif any(t in toks for t in ("mean", "avg", "average")):
                    spec["agg"] = "mean"
                elif any(t in toks for t in ("count", "n", "num")):
                    spec["agg"] = "count"
                else:
                    spec["agg"] = "first"
            return spec if len(spec) > 1 else spec["source"]
    return "TODO"


def suggest_sources(columns) -> str:
    """Printable dict literal of guessed sources: review EVERY line.
    Check especially: sex encoding (profile.male = 1 for male), troponin assay
    and units (ng/L), and which agg (first/max/delta) each column used."""
    lines = ["sources = {"]
    for col in columns:
        lines.append(f"    {col!r}: {_guess(str(col))!r},")
    lines.append("}")
    return "\n".join(lines)


def _check_source(src: str) -> list[str]:
    src = src.removeprefix("missing:")
    if src.startswith("const:"):
        return []
    bad = []
    for alt in src.split("|"):
        alt = alt.strip()
        kind, _, key = alt.partition(".")
        ok = alt in ("profile.age", "profile.male", "profile.female") \
            or (kind == "factor" and key in FACTOR_KEYS) or (kind == "obs" and key in OBS_KEYS)
        if not ok:
            bad.append(alt)
    return bad


def platt_from_validation(p_val, y_val) -> dict:
    """Fit Platt scaling on validation predictions: two numbers (a, b)."""
    from sklearn.linear_model import LogisticRegression

    p = np.clip(np.asarray(p_val, dtype=float), 1e-7, 1 - 1e-7)
    z = np.log(p / (1 - p)).reshape(-1, 1)
    lr = LogisticRegression(C=1e6, max_iter=1000).fit(z, np.asarray(y_val))
    return {"method": "platt", "a": float(lr.coef_[0][0]), "b": float(lr.intercept_[0])}


def _r(x: float) -> float:
    return float(f"{x:.6g}")


QUANTILES = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)  # never min/max (single patients)


def _stats(col: np.ndarray, name: str, warnings: list[str]):
    """(median, [p05, p95], impute_dist, has_nan) from aggregate statistics only."""
    finite = col[~np.isnan(col)]
    has_nan = bool(np.isnan(col).any())
    if len(finite) == 0:
        warnings.append(f"{name}: all values missing in X_train")
        return None, None, None, has_nan
    if len(finite) < MIN_CELL:
        warnings.append(f"{name}: only {len(finite)} non-null values; aggregates withheld (small cell)")
        return None, None, None, has_nan
    if set(np.unique(finite).tolist()) <= {0.0, 1.0}:
        q = _r(float(finite.mean()))  # prevalence
        dist = [[0.0, 0.0], [_r(1 - q), 0.0], [_r(1 - q), 1.0], [1.0, 1.0]]
        return _r(float(np.median(finite))), [0.0, 1.0], dist, has_nan
    vals = [_r(v) for v in np.percentile(finite, [q * 100 for q in QUANTILES])]
    dist = [[0.0, vals[0]]] + [[q, v] for q, v in zip(QUANTILES, vals)] + [[1.0, vals[-1]]]
    return vals[3], [vals[0], vals[-1]], dist, has_nan


def _unwrap_pipeline(model):
    """(imputer, scaler, logistic) when model is [SimpleImputer] [StandardScaler] LogisticRegression."""
    try:
        from sklearn.impute import SimpleImputer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler
    except ImportError:
        return None
    steps = [s for _, s in model.steps] if isinstance(model, Pipeline) else [model]
    imputer = scaler = None
    *pre, last = steps
    if not isinstance(last, LogisticRegression) or last.coef_.shape[0] != 1:
        return None
    for s in pre:
        if isinstance(s, SimpleImputer) and imputer is None and scaler is None:
            imputer = s
        elif isinstance(s, StandardScaler) and scaler is None:
            scaler = s
        else:
            return None
    return imputer, scaler, last


def export_stage1(model, X_train, sources: dict, out_dir: str = "stage1_export", *,
                  name: str = "stage1", metrics: dict | None = None,
                  threshold: float | None = None, calibration: dict | None = None,
                  fill_values: dict | None = None, base_se_logit: float = 0.3,
                  description: str | None = None) -> Path:
    import pandas as pd

    if not isinstance(X_train, pd.DataFrame):
        raise TypeError("X_train must be the training DataFrame (column names = model features)")
    cols = [str(c) for c in X_train.columns]
    unmapped = [c for c in cols if c not in sources or sources[c] == "TODO"]
    if unmapped:
        raise ValueError(f"map these columns in `sources` first: {unmapped}\n{suggest_sources(unmapped)}")
    bad = {c: _check_source(s if isinstance(s, str) else s["source"]) for c, s in sources.items() if c in cols}
    bad = {c: b for c, b in bad.items() if b}
    if bad:
        raise ValueError(f"unknown sources: {bad}. Valid: profile.*, factor.{FACTOR_KEYS}, obs.{OBS_KEYS}")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    X = X_train.astype(float).to_numpy()
    fill_values = fill_values or {}
    warnings: list[str] = []

    fmt, artifact, logistic, native = None, None, None, False
    mod = type(model).__module__
    if mod.startswith("xgboost"):
        booster = model.get_booster() if hasattr(model, "get_booster") else model
        booster.feature_names = cols
        artifact, fmt, native = "model.json", "xgboost_json", True
        booster.save_model(str(out / artifact))
    elif mod.startswith("lightgbm"):
        booster = model.booster_ if hasattr(model, "booster_") else model
        artifact, fmt, native = "model.txt", "lightgbm_txt", True
        booster.save_model(str(out / artifact))
    else:
        parts = _unwrap_pipeline(model)
        if parts is not None:
            imputer, scaler, lr = parts
            fmt = "logistic_json"
            logistic = {
                "intercept": float(lr.intercept_[0]),
                "coefficients": {c: float(w) for c, w in zip(cols, lr.coef_[0])},
            }
            if scaler is not None:
                logistic["scaler_mean"] = {c: float(v) for c, v in zip(cols, scaler.mean_)}
                logistic["scaler_scale"] = {c: float(v) for c, v in zip(cols, scaler.scale_)}
            if imputer is not None:
                for c, v in zip(cols, imputer.statistics_):
                    fill_values.setdefault(c, float(v))
        else:
            import joblib
            import sklearn

            fmt, artifact = "sklearn_joblib", "model.joblib"
            joblib.dump(model, out / artifact)
            warnings.append(f"joblib export: the app needs scikit-learn=={sklearn.__version__} "
                            "(or convert to ONNX with skl2onnx)")

    features = []
    for j, c in enumerate(cols):
        spec = sources[c]
        spec = {"source": spec} if isinstance(spec, str) else dict(spec)
        feat = {"name": c, **spec}
        if not spec["source"].startswith(("missing:", "const:")):
            med, rng, dist, has_nan = _stats(X[:, j], c, warnings)
            if c in fill_values:
                feat["impute"] = _r(fill_values[c])
            elif native and has_nan:
                feat["native_missing"] = True  # tree learned a missing-value branch
                if med is not None:
                    feat["impute"] = med
            elif med is not None:
                feat["impute"] = med
            else:
                feat["native_missing"] = True
            if rng is not None:
                feat["impute_range"] = rng
                feat["impute_dist"] = dist
            if feat.get("transforms"):
                warnings.append(f"{c}: has transforms; impute/impute_range must be in RAW units, "
                                "edit them if X_train holds transformed values")
        features.append(feat)

    if fmt == "logistic_json":
        missing_fill = [f["name"] for f in features if f.get("native_missing")]
        if missing_fill:
            raise ValueError(f"logistic export needs an impute value for {missing_fill}: pass fill_values")

    manifest = {
        "schema_version": 1, "name": name, "format": fmt, "artifact": artifact,
        "logistic": logistic, "features": features, "calibration": calibration,
        "uncertainty": {"base_se_logit": base_se_logit, "samples": 256, "seed": 0},
        "threshold": threshold, "metrics": metrics or {},
        "description": description or f"Stage 1 model exported from HDN ({fmt}).",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    _verify(model, X_train, out, fmt, artifact, logistic, cols)
    print(f"\nExported {len(features)} features as {fmt} to {out.resolve()}")
    for w in warnings:
        print("  WARNING:", w)
    print("Download manifest.json" + (f" and {artifact}" if artifact else "") +
          " -> backend/models/stage1/ ; then run scripts/check_model.py locally.")
    return out


def _verify(model, X_train, out: Path, fmt, artifact, logistic, cols) -> None:
    """Re-load the exported files and compare against the live model on up
    to 500 training rows (in memory only; nothing is written)."""
    Xs = X_train.iloc[:500]
    ref = np.asarray(model.predict_proba(Xs)[:, 1], dtype=float) if hasattr(model, "predict_proba") else None
    A = Xs.astype(float).to_numpy()
    if fmt == "xgboost_json":
        import xgboost as xgb

        b = xgb.Booster()
        b.load_model(str(out / artifact))
        got = b.predict(xgb.DMatrix(A, feature_names=cols, missing=np.nan))
        if ref is None:
            ref = model.predict(xgb.DMatrix(A, feature_names=cols, missing=np.nan))
    elif fmt == "lightgbm_txt":
        import lightgbm as lgb

        got = lgb.Booster(model_file=str(out / artifact)).predict(A)
        if ref is None:
            ref = model.predict(A)
    elif fmt == "logistic_json":
        if np.isnan(A).any():
            print("  verify: skipped exact check (NaNs; app imputes them before the weights)")
            return
        mean = np.array([(logistic.get("scaler_mean") or {}).get(c, 0.0) for c in cols])
        scale = np.array([(logistic.get("scaler_scale") or {}).get(c, 1.0) for c in cols])
        coef = np.array([logistic["coefficients"][c] for c in cols])
        got = 1 / (1 + np.exp(-(logistic["intercept"] + ((A - mean) / scale) @ coef)))
    else:
        import joblib

        got = joblib.load(out / artifact).predict_proba(Xs)[:, 1]
    diff = float(np.max(np.abs(np.asarray(got, dtype=float) - ref)))
    status = "OK" if diff < 1e-4 else "MISMATCH: the app would score differently!"
    print(f"  verify: max |p_export - p_model| = {diff:.2e}  {status}")
    if not math.isfinite(diff) or diff >= 1e-4:
        raise RuntimeError("exported model does not reproduce predictions; check pipeline steps")
