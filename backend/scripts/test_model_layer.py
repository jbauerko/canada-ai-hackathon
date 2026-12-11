"""Offline checks for the pluggable model layer and observation validation.
No Cohere calls. Run from backend/:  .venv/Scripts/python scripts/test_model_layer.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from app import agent  # noqa: E402
from app.scoring import features as F  # noqa: E402
from app.scoring import service  # noqa: E402
from app.scoring.manifest import Manifest  # noqa: E402
from app.schemas import ExtractedObservation, ObservationExtraction  # noqa: E402
from fixtures import NOTE_PATH, low_risk_minimal, mr_shah  # noqa: E402

PASSED = 0


def check(name, cond, detail=""):
    global PASSED
    if not cond:
        raise AssertionError(f"FAIL {name} {detail}")
    PASSED += 1
    print(f"ok  {name}")


def use(manifest: dict, tmp: Path) -> None:
    path = tmp / f"m{abs(hash(json.dumps(manifest, sort_keys=True)))}.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    service._loaded = service.load(path)


def test_mock_scoring():
    service._loaded = service.load(service.MOCK_MANIFEST)
    shah, sparse = mr_shah(), low_risk_minimal()
    r = service.assess(shah)
    check("mock: score in (0,1)", 0 < r.score < 1)
    check("mock: CI brackets score", r.ci_lower <= r.score <= r.ci_upper)
    check("mock: drivers sorted",
          all(abs(a.contribution) >= abs(b.contribution) for a, b in zip(r.drivers, r.drivers[1:])))
    feats = {d.feature: d for d in r.drivers}
    check("mock: troponin peak driver uses raw 342", feats["troponin_elevated"].value == 342.0)
    check("mock: troponin delta = 157", feats["troponin_rising"].value == 157.0)
    check("mock: chest pain denied -> no contribution", "chest_pain" not in feats)
    check("mock: no troponin imputation for Shah", "troponin_elevated" not in r.imputed_fields)
    check("mock: labels shipped", r.feature_labels["sex"] == "Male sex")
    s = service.assess(sparse)
    check("sparse: lower score than Shah", s.score < r.score, f"{s.score} vs {r.score}")
    check("sparse: troponin imputed", "troponin_elevated" in s.imputed_fields)
    check("sparse: wider CI", (s.ci_upper - s.ci_lower) > (r.ci_upper - r.ci_lower))
    check("sparse: deterministic", service.assess(sparse).ci_upper == s.ci_upper)

    mi = service.missing_inputs(sparse)
    check("missing-inputs: sorted by swing", all(a.swing >= b.swing for a, b in zip(mi, mi[1:])))
    top = {m.source for m in mi[:3]}
    check("missing-inputs: troponin near top", any("troponin" in t for t in top), str(top))
    trop = next(m for m in mi if "troponin" in m.source)
    check("missing-inputs: troponin groups peak+delta",
          set(trop.features) == {"troponin_elevated", "troponin_rising"}, str(trop.features))
    check("missing-inputs: none for Shah troponin",
          not any("troponin" in m.source for m in service.missing_inputs(shah)))

    w = service.assess(sparse, {"troponin_elevated": 342.0})
    check("what-if: high troponin raises score", w.score > s.score)
    check("what-if: case untouched", sparse.observations == [])


def test_logistic_scaled_and_occlusion(tmp: Path):
    manifest = {
        "name": "t-logit", "format": "logistic_json",
        "logistic": {"intercept": -1.0, "coefficients": {"a": 0.5, "t": 1.2, "t_missing": 0.7},
                     "scaler_mean": {"a": 60, "t": 2.0}, "scaler_scale": {"a": 10, "t": 1.5}},
        "features": [
            {"name": "a", "source": "profile.age", "impute": 60, "impute_range": [40, 80]},
            {"name": "t", "source": "obs.hs_troponin_i", "agg": "max", "transforms": ["log1p"],
             "impute": 5, "impute_range": [1, 100]},
            {"name": "t_missing", "source": "missing:obs.hs_troponin_i"},
        ],
        "uncertainty": {"base_se_logit": 0.0},
    }
    use(manifest, tmp)
    shah = mr_shah()
    r = service.assess(shah)
    z_age = (64 - 60) / 10 * 0.5
    z_t = (np.log1p(342) - 2.0) / 1.5 * 1.2
    expected = 1 / (1 + np.exp(-(-1.0 + z_age + z_t)))
    check("logistic: exact probability", abs(r.score - expected) < 1e-3, f"{r.score} vs {expected}")
    check("logistic: zero noise + all known -> CI collapses", r.ci_upper - r.ci_lower < 1e-3)

    sparse = low_risk_minimal()
    row = F.build_row(sparse, service.get_model().manifest)
    check("indicator: missing -> 1", row.x[2] == 1.0)
    row2 = F.build_row(sparse, service.get_model().manifest, {"t": 50.0})
    check("indicator: follows overridden sibling -> 0", row2.x[2] == 0.0)

    # occlusion fallback when an adapter has no exact contributions
    m = service.get_model()
    orig = m.adapter.contributions
    m.adapter.contributions = lambda X: None
    occl = {d.feature: d.contribution for d in service.assess(shah).drivers}
    m.adapter.contributions = orig
    imputed_t = (np.log1p(5) - 2.0) / 1.5 * 1.2
    check("occlusion: troponin effect vs imputed",
          abs(occl["t"] - round(z_t - imputed_t, 4)) < 1e-3, str(occl))


def test_platt(tmp: Path):
    manifest = {
        "name": "t-platt", "format": "logistic_json",
        "logistic": {"intercept": 0.0, "coefficients": {"a": 0.0}},
        "features": [{"name": "a", "source": "profile.age", "impute": 50}],
        "calibration": {"method": "platt", "a": 1.0, "b": -2.0},
        "uncertainty": {"base_se_logit": 0.0},
    }
    use(manifest, tmp)
    r = service.assess(mr_shah())
    check("platt: applied", abs(r.score - 1 / (1 + np.exp(2.0))) < 1e-3, str(r.score))


def test_manifest_validation():
    base = {"name": "x", "format": "logistic_json",
            "logistic": {"intercept": 0, "coefficients": {"f": 1}}}
    for bad, why in [
        ({"features": [{"name": "f", "source": "obs.troponinn", "impute": 0}]}, "unknown source"),
        ({"features": [{"name": "f", "source": "obs.hs_troponin_i"}]}, "needs impute"),
        ({"features": [{"name": "f", "source": "TODO", "impute": 0}]}, "unknown source"),
        ({"features": [{"name": "f", "source": "profile.age", "impute": 0,
                        "transforms": ["exp"]}]}, "unknown transform"),
    ]:
        try:
            Manifest.model_validate({**base, **bad})
            check(f"manifest rejects: {why}", False)
        except ValueError as e:
            check(f"manifest rejects: {why}", why in str(e), str(e))


def test_observation_validation():
    note = NOTE_PATH.read_text(encoding="utf-8")
    recs = [
        ("hs_troponin_i", dict(value=185, unit="ng/L", quote="High-sensitivity troponin I 185 ng/L", time_hours=0)),
        ("hs_troponin_i", dict(value=342, unit="ng/L", quote="Repeat high-sensitivity troponin I at 3 hours: 342 ng/L.", time_hours=3)),
        ("nt_probnp", dict(value=1240, unit="ng/L", quote="NT-proBNP 1,240 ng/L")),
        ("creatinine", dict(value=186, unit="µmol/L", quote="Creatinine 186 µmol/L")),
        ("temperature", dict(value=36.5, unit="°C", quote="Temperature 36.5 °C")),
        ("wbc", dict(value=10.8, unit="× 10⁹/L", quote="White blood cell count 10.8 × 10⁹/L")),
        ("ecg_st_elevation", dict(present=False, quote="No ST-segment elevation.")),
        # must be dropped:
        ("ldl", dict(value=3.1, unit="mmol/L", quote="LDL 3.1 mmol/L")),  # fabricated quote
        ("hs_troponin_i", dict(value=999, unit="ng/L", quote="High-sensitivity troponin I 185 ng/L")),  # number mismatch
        ("spo2", dict(value=940, unit="%", quote="SpO2 94% on room air")),  # number mismatch
        ("heart_rate", dict(value=None, quote="Heart rate 98 beats/min")),  # no value
    ]
    extraction = ObservationExtraction(observations=[
        ExtractedObservation(key=k, **kw) for k, kw in recs])
    kept = agent.validate_observations(note, extraction, "e0")
    keys = [(o.key, o.value) for o in kept]
    check("obs: keeps 7 valid", len(kept) == 7, str(keys))
    check("obs: thousands separator", ("nt_probnp", 1240.0) in keys)
    check("obs: boolean finding", ("ecg_st_elevation", False) in keys)
    check("obs: serial troponin kept twice", [k for k, _ in keys].count("hs_troponin_i") == 2)

    glucose_note = "Glucose 220 mg/dL. Troponin 0.05 ng/mL."
    ex2 = ObservationExtraction(observations=[
        ExtractedObservation(key="glucose", value=220, unit="mg/dL", quote="Glucose 220 mg/dL"),
        ExtractedObservation(key="troponin", value=0.05, unit="ng/mL", quote="Troponin 0.05 ng/mL"),
        ExtractedObservation(key="glucose", value=220, unit=None, quote="Glucose 220 mg/dL"),
    ])
    got = {(o.key, round(float(o.value), 2)) for o in agent.validate_observations(glucose_note, ex2, "e1")}
    check("obs: mg/dL glucose -> mmol/L", ("glucose", 12.21) in got, str(got))
    check("obs: ng/mL troponin -> ng/L", ("troponin", 50.0) in got, str(got))
    check("obs: unitless implausible value dropped", len(got) == 2, str(got))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        test_mock_scoring()
        test_logistic_scaled_and_occlusion(tmp)
        test_platt(tmp)
    test_manifest_validation()
    test_observation_validation()
    service._loaded = None
    print(f"\nall {PASSED} checks passed")
