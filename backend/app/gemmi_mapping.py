"""Map one GEMMI-shaped synthetic encounter into the raw HDN schema (app/hdn_schema.py), at import time.

The source dataset and the HDN data are different schemas with different vocabularies, so nothing carries over by
name. Each field is mapped only where the model's vocabulary has a real counterpart; everything else is dropped and
COUNTED in the import report (the intake note, which is stored separately, still records the dropped comorbidities).
Nothing is guessed:

- An ECG row in the source is ONE finding; it fills only the column it states. The other ECG columns stay unknown
  (NULL), never "Normal".
- Oxygen saturation (not in the model's vitals), sodium and urea (not in the source) are simply absent.
- The source has no income quintile or presentation time. Income stays NA; every patient is given the same fixed
  presentation time, and the source's "hours from admission" become offsets from it, which is all the models use.
- A lab has one time in the source, so its collection and result times are equal.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from .hdn_schema import RawRecord

PRESENTATION = datetime(2024, 1, 1, 8, 0, 0, tzinfo=timezone.utc)

COMORBIDITY = {
    "diabetes": "Diabetes",
    "chronic_kidney_disease": "Chronic kidney disease",
    "copd": "Chronic pulmonary disease, including COPD",
    "heart_failure": "Congestive heart failure",
    "dementia": "Dementia",
}
ADMISSION_REASON = {
    "chest pain -- rule out ACS": "Chest discomfort",
    "dyspnea": "Shortness of breath",
    "abdominal pain -- rule out GI cause": "Abdominal pain",
    "acute abdomen -- surgical consult": "Abdominal pain",
    "presyncope": "Lightheadedness",
    "bilateral leg edema -- heart failure workup": "Leg swelling",
}
ECG = {  # source finding -> the one raw column it states
    "normal sinus rhythm": ("rhythm", "Normal sinus"),
    "atrial fibrillation": ("rhythm", "Atrial fibrillation"),
    "ST elevation": ("st_segment", "Elevation"),
    "ST depression": ("st_segment", "Depression"),
    "T-wave inversion": ("t_wave", "Inverted"),
    "non-specific ST changes": ("t_wave", "Nonspecific abnormality"),
    "left bundle branch block": ("conduction_abnormality", "LBBB"),
}
LAB = {  # source name -> (raw test name, unit)
    "troponin_i_ng_l": ("High-sensitivity troponin I", "ng/L"),
    "creatinine_umol_l": ("creatinine", "umol/L"),
    "wbc_10e9_l": ("wbc", "10^9/L"),
    "glucose_mmol_l": ("glucose", "mmol/L"),
    "hemoglobin_g_l": ("haemoglobin", "g/L"),
    "potassium_mmol_l": ("potassium", "mmol/L"),
}
IMAGING = {
    "chest_xray": "X-ray",
    "ct_head": "CT",
    "ct_chest": "CT",
    "echo": "Echocardiography",
    "abdominal_ultrasound": "Ultrasound",
}
VITAL = {  # source column -> (raw vital type, unit); oxygen_saturation is intentionally absent
    "heart_rate": ("hr", "bpm"),
    "systolic_bp": ("sbp", "mmHg"),
    "diastolic_bp": ("dbp", "mmHg"),
    "respiratory_rate": ("respiratory_rate", "breaths/min"),
    "temperature_c": ("temperature", "°C"),
}
VITAL_COLUMNS = ("heart_rate", "systolic_bp", "diastolic_bp", "oxygen_saturation", "respiratory_rate", "temperature_c")


def stamp(hours: float) -> str:
    """Timestamp `hours` after the fixed presentation time, to the second."""
    return (PRESENTATION + timedelta(seconds=round(hours * 3600))).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_raw(
    encounter: str,
    *,
    conditions: list[str],
    reason: str | None,
    ecgs: list[tuple[float, str]],
    vitals: list[tuple],
    labs: list[tuple[str, float, float]],
    imaging: list[tuple[float, str]],
    dropped: Counter,
) -> RawRecord:
    """Raw record for one source encounter. `dropped` tallies (table, value) pairs with no raw equivalent.
    vitals rows are (hours, heart_rate, systolic_bp, diastolic_bp, oxygen_saturation, respiratory_rate,
    temperature_c); labs (name, hours, value); ecgs and imaging (hours, name)."""
    raw = RawRecord(presentation_time=stamp(0), income_quintile=None)
    for condition in conditions:
        if condition in COMORBIDITY:
            raw.comorbidities.append(COMORBIDITY[condition])
        else:
            dropped["comorbidities", condition] += 1
    if reason in ADMISSION_REASON:
        raw.admission_reasons.append(ADMISSION_REASON[reason])
    elif reason:
        dropped["admission_reasons", reason] += 1
    for hours, finding in sorted(ecgs):
        if finding in ECG:
            column, value = ECG[finding]
            raw.ecgs.append((stamp(hours), {column: value}))
        else:
            dropped["ecg", finding] += 1
    for hours, *values in sorted(vitals, key=lambda row: row[0]):
        for column, value in zip(VITAL_COLUMNS, values):
            if column in VITAL and value is not None:
                vital_type, unit = VITAL[column]
                raw.vitals.append((stamp(hours), vital_type, value, unit))
    for name, hours, value in sorted(labs, key=lambda row: row[1]):
        if name in LAB:
            test, unit = LAB[name]
            when = stamp(hours)  # one time in the source: collection = result
            raw.labs.append((f"{encounter}-lab-{len(raw.labs) + 1}", test, value, unit, when, when))
        else:
            dropped["labs", name] += 1
    for hours, order in sorted(imaging):
        if order in IMAGING:
            raw.imaging.append((f"{encounter}-img-{len(raw.imaging) + 1}", IMAGING[order], stamp(hours)))
        else:
            dropped["imaging", order] += 1
    raw.validate()
    return raw
