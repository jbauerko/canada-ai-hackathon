"""Artifact adapters: one small class per export format.

Each adapter takes a float matrix X (rows = cases, columns = manifest feature
order, NaN = unknown passed natively) and returns raw log-odds before
calibration. `contributions` returns exact per-feature log-odds attributions
when the format supports them (logistic weights, tree SHAP); otherwise None
and the service falls back to occlusion (swap each known input for its
imputed value and measure the log-odds change).

Heavy libraries (xgboost, lightgbm, sklearn/joblib, onnxruntime) are imported
only by the adapter that needs them.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np

from .manifest import Manifest

_EPS = 1e-7


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, _EPS, 1 - _EPS)
    return np.log(p / (1 - p))


class Adapter(Protocol):
    def predict_logit(self, X: np.ndarray) -> np.ndarray: ...
    def contributions(self, X: np.ndarray) -> np.ndarray | None: ...


class LogisticAdapter:
    """Inline weights; optional StandardScaler statistics."""

    def __init__(self, manifest: Manifest, base_dir: Path):
        w = manifest.logistic
        assert w is not None
        names = [f.name for f in manifest.features]
        self.coef = np.array([w.coefficients[n] for n in names])
        self.intercept = w.intercept
        self.mean = np.array([(w.scaler_mean or {}).get(n, 0.0) for n in names])
        self.scale = np.array([(w.scaler_scale or {}).get(n, 1.0) or 1.0 for n in names])

    def _z(self, X: np.ndarray) -> np.ndarray:
        if np.isnan(X).any():
            raise ValueError("logistic model received an unknown input with no impute value")
        return (X - self.mean) / self.scale

    def predict_logit(self, X: np.ndarray) -> np.ndarray:
        return self.intercept + self._z(X) @ self.coef

    def contributions(self, X: np.ndarray) -> np.ndarray:
        # relative to the training mean when scaled, to zero otherwise
        return self._z(X) * self.coef


class XGBoostAdapter:
    """Booster saved with save_model('model.json') (or .ubj)."""

    def __init__(self, manifest: Manifest, base_dir: Path):
        import xgboost as xgb

        self.xgb = xgb
        self.names = [f.name for f in manifest.features]
        self.booster = xgb.Booster()
        self.booster.load_model(str(base_dir / manifest.artifact))
        trained = self.booster.feature_names
        if trained is not None and list(trained) != self.names:
            raise ValueError(
                "manifest feature order does not match the booster's feature_names:\n"
                f"  booster:  {list(trained)}\n  manifest: {self.names}"
            )

    def _dm(self, X: np.ndarray):
        return self.xgb.DMatrix(X, feature_names=self.names, missing=np.nan)

    def predict_logit(self, X: np.ndarray) -> np.ndarray:
        return np.asarray(self.booster.predict(self._dm(X), output_margin=True), dtype=float)

    def contributions(self, X: np.ndarray) -> np.ndarray:
        contribs = self.booster.predict(self._dm(X), pred_contribs=True)
        return np.asarray(contribs, dtype=float)[:, :-1]  # last column = bias


class LightGBMAdapter:
    """Booster saved with booster_.save_model('model.txt')."""

    def __init__(self, manifest: Manifest, base_dir: Path):
        import lightgbm as lgb

        self.names = [f.name for f in manifest.features]
        self.booster = lgb.Booster(model_file=str(base_dir / manifest.artifact))
        trained = self.booster.feature_name()
        if trained and list(trained) != self.names:
            raise ValueError(
                "manifest feature order does not match the LightGBM feature_name():\n"
                f"  booster:  {list(trained)}\n  manifest: {self.names}"
            )

    def predict_logit(self, X: np.ndarray) -> np.ndarray:
        return np.asarray(self.booster.predict(X, raw_score=True), dtype=float)

    def contributions(self, X: np.ndarray) -> np.ndarray:
        return np.asarray(self.booster.predict(X, pred_contrib=True), dtype=float)[:, :-1]


class SklearnAdapter:
    """joblib-dumped estimator or Pipeline exposing predict_proba.
    Needs the same scikit-learn version as in HDN; prefer logistic_json,
    xgboost_json or onnx when possible."""

    def __init__(self, manifest: Manifest, base_dir: Path):
        import joblib

        self.names = [f.name for f in manifest.features]
        self.model = joblib.load(base_dir / manifest.artifact)
        trained = getattr(self.model, "feature_names_in_", None)
        if trained is not None and list(trained) != self.names:
            raise ValueError(
                "manifest feature order does not match the estimator's feature_names_in_:\n"
                f"  estimator: {list(trained)}\n  manifest:  {self.names}"
            )
        self.use_frame = trained is not None

    def _input(self, X: np.ndarray):
        if self.use_frame:
            import pandas as pd

            return pd.DataFrame(X, columns=self.names)
        return X

    def predict_logit(self, X: np.ndarray) -> np.ndarray:
        return _logit(np.asarray(self.model.predict_proba(self._input(X))[:, 1], dtype=float))

    def contributions(self, X: np.ndarray) -> None:
        return None


class OnnxAdapter:
    """ONNX graph (e.g. skl2onnx / onnxmltools export) with one float input."""

    def __init__(self, manifest: Manifest, base_dir: Path):
        import onnxruntime as ort

        self.session = ort.InferenceSession(
            str(base_dir / manifest.artifact), providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        outputs = self.session.get_outputs()
        prob = [o for o in outputs if "prob" in o.name.lower()]
        self.output_name = (prob or outputs[-1:])[0].name

    def predict_logit(self, X: np.ndarray) -> np.ndarray:
        out = self.session.run([self.output_name], {self.input_name: X.astype(np.float32)})[0]
        if isinstance(out, list):  # ZipMap: list of {label: prob}
            p = np.array([d.get(1, d.get("1", 0.0)) for d in out], dtype=float)
        else:
            out = np.asarray(out, dtype=float)
            p = out[:, 1] if out.ndim == 2 and out.shape[1] == 2 else out.reshape(-1)
        return _logit(p)

    def contributions(self, X: np.ndarray) -> None:
        return None


ADAPTERS = {
    "logistic_json": LogisticAdapter,
    "xgboost_json": XGBoostAdapter,
    "lightgbm_txt": LightGBMAdapter,
    "sklearn_joblib": SklearnAdapter,
    "onnx": OnnxAdapter,
}


def load_adapter(manifest: Manifest, base_dir: Path) -> Adapter:
    return ADAPTERS[manifest.format](manifest, base_dir)
