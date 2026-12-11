"""Second Look scorer: serves the trained Stage 1 artifacts in backend/model/.

The case is rendered as the eight relational tables the model was trained on
(encounters, comorbidities, admission_reasons, presenting_complaint, ecg,
vitals, labs, imaging), written to a temporary folder as CSV, and scored by the
kit's own code (second_look/suite.py) exactly as run_models.py would: same
loading, unit normalisation, as-of-hour feature frame, text channels
(TF-IDF + BGE-large), booster, and time-varying Platt calibration. Nothing in
the kit is modified, so the app reproduces the HDN predictions.

Several variants of a case (what-if, missing-test scenarios) are scored in one
pass: each becomes its own encounter_num in the same temporary tables.

Timing (hours after presentation): vitals at their stated time or 0; ECG at
its stated time or ECG_DEFAULT_H; a lab's stated time is when its result is
available (collected LAB_TURNAROUND_H earlier); unstated / initial labs are
collected at 0 and resulted at LAB_TURNAROUND_H. The headline score is "as of
now": the time of the latest evidence (at least LAB_TURNAROUND_H when any lab
exists), capped at the model's 6-hour window.
"""
from __future__ import annotations

import csv
import importlib
import json
import logging
import math
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from ..observations import BY_KEY as OBS_BY_KEY
from ..schemas import (
    Driver,
    EcgReading,
    MissingInput,
    ModelFeature,
    ModelInfo,
    PatientCase,
    RiskAssessment,
    TrajectoryPoint,
    utcnow,
)

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
KIT_DIR = BACKEND_DIR / "model"
MODELS_DIR = KIT_DIR / "models"
BGE_DIR = KIT_DIR / "assets" / "bge-large"
CACHE_DIR = KIT_DIR / "cache"
ARTIFACT_FILES = ("manifest.json", "booster.json", "text_models.joblib")

PRESENTATION = datetime(2026, 1, 1, tzinfo=timezone.utc)
LAB_TURNAROUND_H = 1.0
ECG_DEFAULT_H = 1 / 6  # 10 minutes after arrival
IMAGING_DEFAULT_H = 0.5
THREADS = 2

# app observation key -> (model test_name, unit the kit's LAB_RULES accept)
LAB_MAP = {
    "hs_troponin_i": ("high-sensitivity troponin i", "ng/L"),
    "troponin": ("high-sensitivity troponin i", "ng/L"),
    "creatinine": ("creatinine", "umol/L"),
    "glucose": ("glucose", "mmol/L"),
    "hemoglobin": ("haemoglobin", "g/L"),
    "potassium": ("potassium", "mmol/L"),
    "sodium": ("sodium", "mmol/L"),
    "urea": ("urea", "mmol/L"),
    "wbc": ("wbc", "10^9/L"),
}
VITAL_MAP = {
    "heart_rate": ("heart_rate", "bpm"),
    "systolic_bp": ("systolic_bp", "mmHg"),
    "diastolic_bp": ("diastolic_bp", "mmHg"),
    "respiratory_rate": ("respiratory_rate", "breaths/min"),
    "temperature": ("temperature", "C"),
}
# Clinical reference values (not training data) for "what would this missing
# test change": a normal and an abnormal result.
LAB_SCENARIOS = {
    "hs_troponin_i": (4.0, 120.0), "creatinine": (80.0, 250.0), "glucose": (5.5, 14.0),
    "hemoglobin": (140.0, 95.0), "potassium": (4.2, 5.8), "sodium": (140.0, 128.0),
    "urea": (5.0, 18.0), "wbc": (7.0, 15.0),
}
VITAL_SCENARIOS = {
    "heart_rate": (75.0, 120.0), "systolic_bp": (130.0, 90.0), "diastolic_bp": (80.0, 55.0),
    "respiratory_rate": (16.0, 28.0), "temperature": (36.8, 38.5),
}
ECG_SCENARIOS = {
    "normal": dict(rhythm="Normal sinus", st_segment="Normal", t_wave="Normal", q_wave="Normal"),
    "ischemic": dict(rhythm="Normal sinus", st_segment="Depression", t_wave="Inverted", q_wave="Normal"),
    "st_elevation": dict(rhythm="Normal sinus", st_segment="Elevation", t_wave="Normal", q_wave="Normal"),
}

TABLE_COLUMNS = {
    "encounters": ["encounter_num", "hospital_num", "presentation_time", "age", "sex", "income_quintile"],
    "comorbidities": ["encounter_num", "comorbidity"],
    "admission_reasons": ["encounter_num", "admission_reason"],
    "presenting_complaint": ["encounter_num", "complaint_text"],
    "ecg": ["encounter_num", "performed_date_time", "rhythm", "st_segment", "t_wave", "q_wave",
            "affected_region", "conduction_abnormality"],
    "vitals": ["encounter_num", "measurement_time", "vital_type", "value", "unit"],
    "labs": ["encounter_num", "lab_id", "test_name", "value", "unit", "collection_time",
             "result_available_time"],
    "imaging": ["encounter_num", "order_id", "modality", "order_time"],
}


def _ts(hours: float) -> str:
    return (PRESENTATION + timedelta(hours=float(hours))).isoformat()


# ---------------------------------------------------------------- case -> rows ---

@dataclass
class Variant:
    """One encounter's rows, before writing (lists of dicts per table)."""
    rows: dict[str, list[dict]] = field(default_factory=lambda: {k: [] for k in TABLE_COLUMNS})
    latest_h: float = 0.0  # time of the latest evidence

    def touch(self, h: float) -> None:
        self.latest_h = max(self.latest_h, h)

    def add_lab(self, key: str, value: float, time_hours: float | None) -> None:
        test, unit = LAB_MAP[key]
        if time_hours is None or time_hours <= 0:
            collect, result = 0.0, LAB_TURNAROUND_H
        else:
            result = float(time_hours)
            collect = max(0.0, result - LAB_TURNAROUND_H)
        self.rows["labs"].append({"lab_id": f"L{len(self.rows['labs'])}", "test_name": test,
                                  "value": value, "unit": unit,
                                  "collection_time": _ts(collect), "result_available_time": _ts(result)})
        self.touch(result)

    def add_vital(self, key: str, value: float, time_hours: float | None) -> None:
        vtype, unit = VITAL_MAP[key]
        t = max(0.0, time_hours or 0.0)
        self.rows["vitals"].append({"measurement_time": _ts(t), "vital_type": vtype,
                                    "value": value, "unit": unit})
        self.touch(t)

    def add_ecg(self, ecg: dict, time_hours: float | None) -> None:
        t = ECG_DEFAULT_H if time_hours is None else max(0.0, time_hours)
        row = {"performed_date_time": _ts(t)}
        for col in TABLE_COLUMNS["ecg"][2:]:
            row[col] = ecg.get(col)
        self.rows["ecg"].append(row)
        self.touch(t)


def case_variant(case: PatientCase) -> Variant:
    v = Variant()
    p = case.profile
    v.rows["encounters"].append({
        "hospital_num": None, "presentation_time": _ts(0), "age": p.age,
        "sex": {"male": "M", "female": "F"}.get(p.sex or ""), "income_quintile": None})
    enc = case.encounter
    for c in enc.comorbidities:
        v.rows["comorbidities"].append({"comorbidity": c.value})
    for r in enc.admission_reasons:
        v.rows["admission_reasons"].append({"admission_reason": r.value})
    if enc.complaints:
        v.rows["presenting_complaint"].append(
            {"complaint_text": " ".join(c.text for c in enc.complaints)})
    for e in enc.ecgs:
        v.add_ecg(e.model_dump(), e.time_hours)
    for i in enc.imaging:
        t = IMAGING_DEFAULT_H if i.time_hours is None else max(0.0, i.time_hours)
        v.rows["imaging"].append({"order_id": f"I{len(v.rows['imaging'])}", "modality": i.value,
                                  "order_time": _ts(t)})
    for o in case.observations:
        if isinstance(o.value, bool):
            continue
        if o.key in LAB_MAP:
            v.add_lab(o.key, float(o.value), o.time_hours)
        elif o.key in VITAL_MAP:
            v.add_vital(o.key, float(o.value), o.time_hours)
    return v


def _copy(v: Variant) -> Variant:
    return Variant(rows={k: [dict(r) for r in rs] for k, rs in v.rows.items()}, latest_h=v.latest_h)


# ---------------------------------------------------------------- scorer ---

class SecondLookScorer:
    def __init__(self, name: str = "embedding"):
        self.dir = MODELS_DIR / name
        missing = [f for f in ARTIFACT_FILES if not (self.dir / f).is_file()]
        if missing:
            raise FileNotFoundError(f"{self.dir} lacks {missing}")
        kit = str(KIT_DIR / "second_look")
        if kit not in sys.path:
            sys.path.insert(0, kit)  # the kit's modules import each other by bare name
        self.suite = importlib.import_module("suite")
        self.p = importlib.import_module("pipeline")
        import joblib
        import xgboost as xgb

        self.manifest = json.loads((self.dir / "manifest.json").read_text(encoding="utf-8"))
        if self.manifest.get("schema_version") != 4:
            raise ValueError("Second Look artifact schema_version must be 4")
        self.spec = {k: set(v) if k in ("extras", "drop_groups", "exclude") else v
                     for k, v in self.manifest["spec"].items()}
        self.names = self.manifest["features"]
        self.fitted = joblib.load(self.dir / "text_models.joblib")
        self.booster = xgb.Booster(params={"nthread": THREADS})
        self.booster.load_model(self.dir / "booster.json")
        self.xgb = xgb
        self.notes: list[str] = []
        self.bge = self._check_bge()
        logger.info("Loaded Second Look model %s (%d inputs, BGE %s)", self.manifest["model"],
                    len(self.names), "on" if self.bge else "off")

    @property
    def name(self) -> str:
        return self.manifest["model"]

    def _check_bge(self) -> bool:
        if "bge" not in self.spec.get("extras", ()):
            return False
        if not all((BGE_DIR / f).is_file() for f in ("model.onnx", "tokenizer.json")):
            self.notes.append("BGE-large encoder not installed: embedding text channels are "
                              "treated as missing (run backend/model/run_models.py --download-bge)")
            return False
        if self.p.fingerprints(BGE_DIR) != self.manifest["encoder_sha256"]:
            self.notes.append("BGE-large files differ from the training checkpoint: embedding "
                              "text channels are treated as missing")
            return False
        return True

    # ---- core: score variants at cutoffs ----

    def _load(self, variants: list[Variant]):
        with tempfile.TemporaryDirectory(prefix="second_look_") as tmp:
            for table, columns in TABLE_COLUMNS.items():
                with open(Path(tmp) / f"{table}.csv", "w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=columns)
                    w.writeheader()
                    for i, v in enumerate(variants):
                        for row in v.rows[table]:
                            w.writerow({**{c: None for c in columns}, **row, "encounter_num": f"v{i:04d}"})
            d = self.suite.load(Path(tmp))
        return d

    def _text_scores(self, d):
        if self.bge:
            texts = self.suite.collect_texts(self.suite.documents(d, self.suite.exclusions(self.spec)),
                                             self.spec)
            vectors = self.suite.embed_texts(texts, BGE_DIR, THREADS, CACHE_DIR)
            return self.suite.score_text(d, self.spec, self.fitted, vectors)
        plain = {**self.spec, "extras": set(self.spec.get("extras", ())) - {"bge"}}
        scores = self.suite.score_text(d, plain, self.fitted, {})
        for name, _, _ in self.suite.channels(self.spec):
            scores.setdefault(name, np.full(len(d["ids"]), np.nan))
        return scores

    def _matrix(self, d, scores, cutoff):
        """cutoff: scalar or one value per variant, in the order of d["ids"]."""
        s = self.suite
        table = s.with_text(s.frame(d, self.manifest["vocab"], cutoff), d, scores, cutoff)
        return table[self.names].to_numpy(np.float32)

    def _predict(self, X, cutoff):
        a, b = self.suite.calibration_at(self.manifest["calibration"], cutoff)
        margin = self.booster.inplace_predict(X, predict_type="margin").astype(np.float64)
        return self.suite.calibrated(margin, a, b), a, b

    def _scores_at(self, variants: list[Variant], cutoffs: list[float]) -> np.ndarray:
        d = self._load(variants)
        order = [int(k[1:]) for k in d["ids"]]  # ids sort as v0000, v0001, ...
        cut = np.asarray([cutoffs[i] for i in order], dtype=float)
        prob, _, _ = self._predict(self._matrix(d, self._text_scores(d), cut), cut)
        out = np.empty(len(variants))
        out[order] = prob
        return out

    # ---- public API ----

    def now(self, v: Variant) -> float:
        return float(min(max(v.latest_h, 0.0), self.suite.WINDOW_H))

    def assess(self, case: PatientCase, as_of_hours: float | None = None) -> RiskAssessment:
        v = case_variant(case)
        cutoff = self.now(v) if as_of_hours is None else float(min(max(as_of_hours, 0.0), 6.0))
        d = self._load([v])
        scores = self._text_scores(d)
        X = self._matrix(d, scores, cutoff)
        prob, a, b = self._predict(X, cutoff)

        contrib = self.booster.predict(self.xgb.DMatrix(X, nthread=THREADS), pred_contribs=True)
        contrib = contrib.astype(np.float64)[0]
        logodds = contrib[:-1] * float(b)  # calibrated log-odds per input
        _, base, grouped, feature_pp = self.suite.explain(self.booster, X, a, b, self.names, THREADS)

        drivers = []
        for j in np.argsort(-np.abs(logodds))[:15]:
            if abs(logodds[j]) < 5e-3:
                break
            name = self.names[j]
            drivers.append(Driver(feature=name, contribution=round(float(logodds[j]), 4),
                                  value=_display(name, float(X[0, j]))))

        grid = [h for h in self.suite.AS_OF_HOURS if h < cutoff] + [cutoff]
        traj_d = self._load([v] * len(grid))
        traj = self._scores_from_loaded(traj_d, grid)
        return RiskAssessment(
            score=round(float(prob[0]), 4),
            ci_lower=round(float(prob[0]), 4),
            ci_upper=round(float(prob[0]), 4),
            drivers=drivers,
            imputed_fields=self._missing_evidence(v),
            model=self.name,
            assessed_at=utcnow(),
            feature_labels={**{n: feature_label(n) for n in self.names},
                            **{k: _evidence_label(k) for k in self._missing_evidence(v)}},
            baseline=round(float(base[0]), 4),
            driver_groups={g: round(float(val[0]), 4) for g, val in grouped.items()},
            trajectory=[TrajectoryPoint(hours=h, score=round(float(s), 4)) for h, s in zip(grid, traj)],
            as_of_hours=round(cutoff, 2),
            notes=list(self.notes),
        )

    def _scores_from_loaded(self, d, cutoffs):
        order = [int(k[1:]) for k in d["ids"]]
        cut = np.asarray([cutoffs[i] for i in order], dtype=float)
        prob, _, _ = self._predict(self._matrix(d, self._text_scores(d), cut), cut)
        out = np.empty(len(cutoffs))
        out[order] = prob
        return out

    def _missing_evidence(self, v: Variant) -> list[str]:
        have_labs = {r["test_name"] for r in v.rows["labs"]}
        have_vit = {r["vital_type"] for r in v.rows["vitals"]}
        out = [f"lab:{k}" for k in LAB_SCENARIOS if LAB_MAP[k][0] not in have_labs]
        out += [f"vital:{k}" for k in VITAL_SCENARIOS if VITAL_MAP[k][0] not in have_vit]
        if not v.rows["ecg"]:
            out.append("ecg")
        if not v.rows["presenting_complaint"]:
            out.append("complaint")
        if not v.rows["comorbidities"]:
            out.append("comorbidities")
        return out

    def missing_inputs(self, case: PatientCase) -> list[MissingInput]:
        """Score range if each missing test came back normal vs abnormal (and
        a repeat troponin, stable vs rising, when only one has been drawn)."""
        base = case_variant(case)
        now = self.now(base)
        scenarios: list[tuple[str, str, str, list[Variant], float]] = []
        have_labs = {r["test_name"] for r in base.rows["labs"]}
        for key, values in LAB_SCENARIOS.items():
            if LAB_MAP[key][0] in have_labs:
                continue
            vs = []
            for value in values:
                v = _copy(base)
                v.add_lab(key, value, None)
                vs.append(v)
            scenarios.append((f"lab:{key}", OBS_BY_KEY[key].label, "lab", vs, max(now, LAB_TURNAROUND_H)))
        trop = [r for r in base.rows["labs"] if r["test_name"] == LAB_MAP["hs_troponin_i"][0]]
        if len(trop) == 1:
            first = float(trop[0]["value"])
            t_next = min(now + 3.0, 6.0)
            vs = []
            for value in (first, first * 1.5 + 20.0):  # stable vs clearly rising
                v = _copy(base)
                v.add_lab("hs_troponin_i", value, t_next)
                vs.append(v)
            scenarios.append(("lab:repeat_troponin", "Repeat high-sensitivity troponin",
                              "lab", vs, t_next))
        have_vit = {r["vital_type"] for r in base.rows["vitals"]}
        for key, values in VITAL_SCENARIOS.items():
            if VITAL_MAP[key][0] in have_vit:
                continue
            vs = []
            for value in values:
                v = _copy(base)
                v.add_vital(key, value, 0.0)
                vs.append(v)
            scenarios.append((f"vital:{key}", OBS_BY_KEY[key].label, "vital", vs, max(now, 0.0)))
        if not base.rows["ecg"] and "ecg" not in self.suite.exclusions(self.spec):
            vs = []
            for ecg in ECG_SCENARIOS.values():
                v = _copy(base)
                v.add_ecg(ecg, None)
                vs.append(v)
            scenarios.append(("ecg", "12-lead ECG", "ecg", vs, max(now, ECG_DEFAULT_H)))
        if not scenarios:
            return []
        flat = [v for *_, vs, _ in scenarios for v in vs]
        cuts = [c for *_, vs, c in scenarios for _ in vs]
        probs = self._scores_at(flat, cuts)
        out, k = [], 0
        for source, label, group, vs, _ in scenarios:
            ps = probs[k:k + len(vs)]
            k += len(vs)
            out.append(MissingInput(source=source, label=label, group=group, features=[],
                                    score_low=round(float(ps.min()), 4),
                                    score_high=round(float(ps.max()), 4),
                                    swing=round(float(ps.max() - ps.min()), 4)))
        out.sort(key=lambda m: m.swing, reverse=True)
        return out

    def info(self) -> ModelInfo:
        m = self.manifest
        return ModelInfo(
            name=self.name, format="second_look", is_mock=False,
            description=(f"Second Look {m['model']}: XGBoost over {len(self.names)} inputs from the "
                         f"eight GEMINI-Vital tables, TF-IDF + BGE-large text channels, time-varying "
                         f"Platt calibration (0-6 h). Trained on {m.get('n_train')} encounters, "
                         f"calibrated on {m.get('n_calibration')}."
                         + (" " + " ".join(self.notes) if self.notes else "")),
            metrics={}, threshold=None, calibration="platt (time-varying)",
            manifest_path=str(self.dir / "manifest.json"),
            features=[ModelFeature(name=n, label=feature_label(n),
                                   source=self.suite.driver_group(n), agg="") for n in self.names],
        )


# ---------------------------------------------------------------- labels ---

_STAT = {"first": "first", "last": "latest", "min": "lowest", "max": "peak", "mean": "mean",
         "std": "variability", "count": "number of results", "delta": "change",
         "first_minute": "first result time", "last_minute": "latest result time"}
_LAB = {"high-sensitivity troponin i": "hs-troponin I", "creatinine": "Creatinine",
        "glucose": "Glucose", "haemoglobin": "Hemoglobin", "potassium": "Potassium",
        "sodium": "Sodium", "urea": "Urea", "wbc": "WBC"}
_VIT = {"hr": "Heart rate", "sbp": "Systolic BP", "dbp": "Diastolic BP",
        "respiratory_rate": "Respiratory rate", "temperature": "Temperature"}
_FIXED = {"age": "Age", "sex_male": "Male sex", "hospital_num": "Hospital",
          "income_quintile": "Income quintile", "asof__hours": "Hours since arrival",
          "text__sparse_word": "Complaint wording (TF-IDF words)",
          "text__sparse_char": "Complaint wording (TF-IDF characters)",
          "bge__complaint": "Complaint meaning (BGE embedding)",
          "bge__comorb": "History meaning (BGE embedding)",
          "bge__reason": "Admission reason meaning (BGE embedding)",
          "bge__ecg": "ECG report meaning (BGE embedding)",
          "ecg__minutes": "Time of latest ECG", "sym__hx_chest_pain": "History of chest pain"}


def feature_label(name: str) -> str:
    if name in _FIXED:
        return _FIXED[name]
    head, _, rest = name.partition("__")
    if head == "lab":
        test, _, stat = rest.rpartition("__")
        return f"{_LAB.get(test, test)} ({_STAT.get(stat, stat)})"
    if head in ("vit",):
        m, _, stat = rest.rpartition("__")
        return f"{_VIT.get(m, m)} ({'first' if stat == 'first' else 'time of first'})"
    if head == "ecg":
        col, _, val = rest.partition("=")
        return f"ECG {col.replace('_', ' ')}: {val}"
    if head == "comorb":
        return f"History: {rest}"
    if head == "reason":
        return f"Reason: {rest}"
    if head == "sym":
        return f"Symptom: {rest.replace('_', ' ')}"
    if head == "att":
        return f"Symptom {rest.replace('_', ' ')}"
    if head == "imaging":
        return f"{rest.split('__')[0]} orders"
    return name


def _evidence_label(key: str) -> str:
    kind, _, k = key.partition(":")
    if kind in ("lab", "vital") and k in OBS_BY_KEY:
        return OBS_BY_KEY[k].label
    return {"ecg": "12-lead ECG", "complaint": "Presenting complaint",
            "comorbidities": "Medical history"}.get(key, key)


def _display(name: str, x: float) -> float | bool | None:
    if math.isnan(x):
        return None
    if "=" in name or name.startswith(("comorb__", "reason__")):
        return bool(x)
    return round(x, 3)


def available(name: str) -> bool:
    return all((MODELS_DIR / name / f).is_file() for f in ARTIFACT_FILES)


__all__ = ["SecondLookScorer", "available", "case_variant", "EcgReading"]
