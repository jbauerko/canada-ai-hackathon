"""Numerical helpers reused from the synthetic HDN experiments."""

import numpy as np

import features
import loader


TEXT_FIELDS = ("complaint", "comorbidity", "ecg")


TEXT_DIMS = {"complaint": 32, "comorbidity": 16, "ecg": 16}


ECG_FIELDS = loader.TABLES["ecg"][2:]


VITAL_STATS = ("latest", "delta", "slope", "range", "median", "std")


ECG_COMPONENTS = tuple(dict.fromkeys((*features.ECG_BASIC.values(),
                                      *features.ECG_EXP.values())))


SERIAL_NAMES = [f"{typ}_{stat}" for typ in loader.VITAL_TYPES for stat in VITAL_STATS]


def serial_row(obs, cutoff):
    values = []
    for vital in loader.VITAL_TYPES:
        series = [(t, v) for t, v in obs["vit"].get(vital, ()) if 0 <= t <= cutoff]
        # Average ties so conflicting values at one timestamp cannot create a trend.
        times, groups = np.unique([t for t, _ in series], return_inverse=True)
        if len(times) < 2:
            values.extend([np.nan] * len(VITAL_STATS))
            continue
        readings = np.bincount(groups, weights=[v for _, v in series]) / np.bincount(groups)
        centered = times - times.mean()
        values.extend((readings[-1], readings[-1] - readings[0],
                       float(centered @ readings / (centered @ centered)),
                       np.ptp(readings), np.median(readings), np.std(readings)))

    for component in ECG_COMPONENTS:
        observed = [(time, comp[component] == "present")
                    for time, comp in obs["ecgs"]
                    if 0 <= time <= cutoff and component in comp]
        first, last = (observed[0], observed[-1]) if observed else ((0, False), (0, False))
        values.append(int(last[1]) - int(first[1]) if last[0] > first[0] else np.nan)
    return values


SERIAL_NAMES += [f"ecg_{component}_transition" for component in ECG_COMPONENTS]


_EPS = 1e-6


def _logit(p):
    p = np.clip(np.asarray(p, float), _EPS, 1 - _EPS)
    return np.log(p / (1 - p))


def fit_platt(p_raw, y) -> dict:
    """Platt scaling: P(y=1) = sigmoid(a + b*logit(raw)), two parameters,
    fit by IRLS on validation. Monotone and strictly smooth (no ties, no
    exact 0/1) -- the isotonic calibrator used in Stage 1 collapses
    text-arm scores to a handful of steps with 0.0/1.0 ends, which makes
    log loss and top-k budgets meaningless."""
    z, y = _logit(p_raw), np.asarray(y, float)
    A = np.column_stack([np.ones_like(z), z])
    b = np.array([0.0, 1.0])
    for _ in range(50):
        mu = 1 / (1 + np.exp(-np.clip(A @ b, -30, 30)))
        W = mu * (1 - mu) + 1e-9
        step = np.linalg.solve(A.T @ (A * W[:, None]) + 1e-8 * np.eye(2),
                               A.T @ (y - mu))
        b = b + step
        if np.abs(step).max() < 1e-8:
            break
    return {"kind": "platt", "a": float(b[0]), "b": float(b[1])}


def apply_platt(p_raw, cal: dict) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(cal["a"] + cal["b"] * _logit(p_raw),
                                    -30, 30)))


def fit_intercept(p_raw, y) -> dict:
    """Platt scaling with the slope fixed at 1: only the intercept is fit (Newton steps)."""
    z, y = _logit(p_raw), np.asarray(y, float)
    a = 0.0
    for _ in range(50):
        mu = 1 / (1 + np.exp(-np.clip(a + z, -30, 30)))
        step = (y - mu).sum() / ((mu * (1 - mu)).sum() + 1e-9)
        a += step
        if abs(step) < 1e-8:
            break
    return {"kind": "platt", "a": float(a), "b": 1.0}
