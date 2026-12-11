"""Clinical observation catalogue: vitals, labs, ECG findings, symptoms.

Every measurement the extractor may pull from a note is declared here once,
with its canonical (Canadian SI) unit, accepted alternate units, and a
plausible range. The model manifest refers to these keys as `obs.<key>`, so
adding a key here is all it takes to make a new model input extractable.

Validation is deterministic and runs after the LLM: a value is kept only when
its quote is a verbatim substring of the note, the quote contains the number
as written, the unit converts to the canonical unit, and the converted value
falls inside the plausible range. Anything else is dropped (and logged), so a
number cannot be fabricated into the model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Literal

ObservationGroup = Literal["vital", "lab", "ecg", "symptom"]
Kind = Literal["number", "boolean"]

Converter = Callable[[float], float]


def _mul(k: float) -> Converter:
    return lambda v: v * k


_ID: Converter = lambda v: v  # noqa: E731


@dataclass(frozen=True)
class ObservationDef:
    key: str
    label: str
    group: ObservationGroup
    kind: Kind
    unit: str | None = None  # canonical unit (None for boolean findings)
    low: float | None = None  # plausible range, canonical unit
    high: float | None = None
    # normalized unit spelling -> converter into the canonical unit
    units: dict[str, Converter] = field(default_factory=dict)
    hint: str = ""  # extra guidance for the extractor prompt


def _norm_unit(unit: str) -> str:
    u = unit.strip().lower()
    u = u.replace("µ", "u").replace("μ", "u").replace("²", "2").replace("⁹", "9")
    u = u.replace("°", "").replace("deg", "")  # °C / degC / C all -> "c"
    return re.sub(r"\s+", "", u)


def _num(key, label, group, unit, low, high, units=None, hint=""):
    accepted = {_norm_unit(unit): _ID}
    for spelling, conv in (units or {}).items():
        accepted[_norm_unit(spelling)] = conv
    return ObservationDef(key, label, group, "number", unit, low, high, accepted, hint)


def _bool(key, label, group, hint=""):
    return ObservationDef(key, label, group, "boolean", hint=hint)


_MMOL_EQ = {"mEq/L": _ID}
_TROP_UNITS = {"pg/mL": _ID, "ng/mL": _mul(1000.0), "ug/L": _mul(1000.0)}

CATALOGUE: tuple[ObservationDef, ...] = (
    # ---- vitals ----
    _num("systolic_bp", "Systolic blood pressure", "vital", "mmHg", 40, 300,
         hint="from a BP reading like 148/92, the first number"),
    _num("diastolic_bp", "Diastolic blood pressure", "vital", "mmHg", 20, 200,
         hint="from a BP reading like 148/92, the second number"),
    _num("heart_rate", "Heart rate", "vital", "beats/min", 20, 250,
         {"bpm": _ID, "/min": _ID, "beats per minute": _ID}),
    _num("respiratory_rate", "Respiratory rate", "vital", "breaths/min", 4, 80,
         {"/min": _ID, "breaths per minute": _ID}),
    _num("temperature", "Temperature", "vital", "°C", 30, 45,
         {"C": _ID, "degC": _ID, "°F": lambda f: (f - 32) / 1.8, "F": lambda f: (f - 32) / 1.8}),
    _num("spo2", "Oxygen saturation (SpO2)", "vital", "%", 40, 100),
    _num("weight", "Weight", "vital", "kg", 20, 350, {"lb": _mul(0.45359237), "lbs": _mul(0.45359237)}),
    _num("bmi", "Body mass index", "vital", "kg/m2", 10, 90),
    # ---- cardiac biomarkers ----
    _num("hs_troponin_i", "High-sensitivity troponin I", "lab", "ng/L", 0, 200000, _TROP_UNITS,
         hint="high-sensitivity troponin I; each serial value is its own record"),
    _num("hs_troponin_t", "High-sensitivity troponin T", "lab", "ng/L", 0, 200000, _TROP_UNITS,
         hint="high-sensitivity troponin T; each serial value is its own record"),
    _num("troponin", "Troponin (assay unspecified)", "lab", "ng/L", 0, 200000, _TROP_UNITS,
         hint="only when the note does not say I/T or high-sensitivity"),
    _num("ck", "Creatine kinase", "lab", "U/L", 0, 100000, {"IU/L": _ID}),
    _num("ck_mb", "CK-MB", "lab", "ug/L", 0, 1000, {"ng/mL": _ID}),
    _num("nt_probnp", "NT-proBNP", "lab", "ng/L", 0, 100000, {"pg/mL": _ID}),
    _num("bnp", "BNP", "lab", "ng/L", 0, 10000, {"pg/mL": _ID}),
    # ---- hematology ----
    _num("hemoglobin", "Hemoglobin", "lab", "g/L", 30, 250, {"g/dL": _mul(10.0)}),
    _num("wbc", "White blood cell count", "lab", "x10^9/L", 0, 500,
         {"10^9/L": _ID, "x 10^9/L": _ID, "×10^9/L": _ID, "10*9/L": _ID, "K/uL": _ID}),
    _num("platelets", "Platelet count", "lab", "x10^9/L", 1, 2000,
         {"10^9/L": _ID, "x 10^9/L": _ID, "×10^9/L": _ID, "10*9/L": _ID, "K/uL": _ID}),
    _num("inr", "INR", "lab", "ratio", 0.5, 15),
    # ---- chemistry ----
    _num("sodium", "Sodium", "lab", "mmol/L", 90, 200, _MMOL_EQ),
    _num("potassium", "Potassium", "lab", "mmol/L", 1, 10, _MMOL_EQ),
    _num("chloride", "Chloride", "lab", "mmol/L", 50, 150, _MMOL_EQ),
    _num("bicarbonate", "Bicarbonate", "lab", "mmol/L", 2, 60, _MMOL_EQ),
    _num("urea", "Urea", "lab", "mmol/L", 0.5, 100, {"mg/dL": _mul(0.357)},
         hint="urea or BUN"),
    _num("creatinine", "Creatinine", "lab", "umol/L", 10, 3000, {"mg/dL": _mul(88.4)},
         hint="current measured value only, not a stated baseline"),
    _num("egfr", "Estimated GFR", "lab", "mL/min/1.73m2", 1, 200, {"mL/min": _ID}),
    _num("glucose", "Blood glucose", "lab", "mmol/L", 0.5, 80, {"mg/dL": _mul(1 / 18.016)}),
    _num("hba1c", "HbA1c", "lab", "%", 3, 20),
    _num("magnesium", "Magnesium", "lab", "mmol/L", 0.1, 5, {"mg/dL": _mul(0.4114)}),
    _num("calcium", "Calcium", "lab", "mmol/L", 0.5, 5, {"mg/dL": _mul(0.2495)}),
    _num("albumin", "Albumin", "lab", "g/L", 5, 70, {"g/dL": _mul(10.0)}),
    _num("alt", "ALT", "lab", "U/L", 1, 10000, {"IU/L": _ID}),
    _num("ast", "AST", "lab", "U/L", 1, 10000, {"IU/L": _ID}),
    _num("lactate", "Lactate", "lab", "mmol/L", 0.1, 30),
    _num("total_cholesterol", "Total cholesterol", "lab", "mmol/L", 0.5, 30, {"mg/dL": _mul(1 / 38.67)}),
    _num("ldl", "LDL cholesterol", "lab", "mmol/L", 0.1, 20, {"mg/dL": _mul(1 / 38.67)}),
    _num("hdl", "HDL cholesterol", "lab", "mmol/L", 0.05, 5, {"mg/dL": _mul(1 / 38.67)}),
    _num("triglycerides", "Triglycerides", "lab", "mmol/L", 0.1, 100, {"mg/dL": _mul(1 / 88.57)}),
    # ---- ECG findings ----
    _bool("ecg_st_elevation", "ECG: ST-segment elevation", "ecg"),
    _bool("ecg_st_depression", "ECG: ST-segment depression", "ecg"),
    _bool("ecg_t_wave_inversion", "ECG: T-wave inversion", "ecg"),
    _bool("ecg_q_waves", "ECG: pathological Q waves", "ecg"),
    _bool("ecg_lbbb", "ECG: left bundle branch block", "ecg"),
    _bool("ecg_atrial_fibrillation", "ECG: atrial fibrillation", "ecg",
          hint="false when the rhythm is stated as sinus"),
    # ---- presenting symptoms ----
    _bool("chest_pain", "Chest pain or pressure", "symptom"),
    _bool("dyspnea", "Shortness of breath", "symptom"),
    _bool("diaphoresis", "Diaphoresis (sweating)", "symptom"),
    _bool("nausea_vomiting", "Nausea or vomiting", "symptom"),
    _bool("syncope", "Syncope or presyncope", "symptom",
          hint="lightheadedness counts as presyncope"),
)

BY_KEY: dict[str, ObservationDef] = {d.key: d for d in CATALOGUE}
OBSERVATION_KEYS: tuple[str, ...] = tuple(BY_KEY)


# ---------- deterministic validation helpers ----------

def to_canonical(defn: ObservationDef, value: float, unit: str | None) -> float | None:
    """Convert to the canonical unit; None when the unit is unrecognized AND
    the raw value is implausible in canonical units (an unknown unit whose
    value already looks canonical is accepted)."""
    if unit:
        conv = defn.units.get(_norm_unit(unit))
        if conv is not None:
            value = conv(value)
        elif not in_range(defn, value):
            return None
    return value if in_range(defn, value) else None


def in_range(defn: ObservationDef, value: float) -> bool:
    if defn.low is not None and value < defn.low:
        return False
    if defn.high is not None and value > defn.high:
        return False
    return True


_WS = re.compile(r"\s+")
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")


def normalize_text(text: str) -> str:
    return _WS.sub(" ", text.replace("µ", "u").replace("μ", "u")).strip()


def quote_in_note(quote: str, note: str) -> bool:
    q = normalize_text(quote)
    return bool(q) and q in normalize_text(note)


def number_in_quote(value: float, quote: str) -> bool:
    """The quote must contain the raw value as written (1,240 == 1240)."""
    for m in _NUMBER.finditer(quote):
        try:
            if abs(float(m.group().replace(",", "")) - value) < 1e-6:
                return True
        except ValueError:
            continue
    return False


def prompt_catalogue() -> str:
    """Catalogue listing for the extraction prompt."""
    lines = []
    for d in CATALOGUE:
        what = f"number in {d.unit}" if d.kind == "number" else "finding present true/false"
        extra = f" ({d.hint})" if d.hint else ""
        lines.append(f"- {d.key}: {d.label} [{d.group}; {what}]{extra}")
    return "\n".join(lines)
