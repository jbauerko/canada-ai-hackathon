"""Structured demo cases built WITHOUT the LLM, for offline model checks.

mr_shah() mirrors data/demo/mr_shah_admission_note.txt (the challenge's
synthetic admission note) as extraction would produce it.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.observations import BY_KEY  # noqa: E402
from app.schemas import (  # noqa: E402
    RISK_FACTOR_LABELS, CodedItem, ComplaintText, EcgReading, Encounter, Entry, EntryType,
    Observation, PatientCase, PatientProfile, RiskFactor, utcnow,
)

NOTE_PATH = Path(__file__).resolve().parents[1] / "data" / "demo" / "mr_shah_admission_note.txt"


def _case(age, sex, present: dict[str, str], denied: dict[str, str], obs: list[tuple]) -> PatientCase:
    now = utcnow()
    factors = []
    for key, label in RISK_FACTOR_LABELS.items():
        if key in present:
            factors.append(RiskFactor(key=key, label=label, present=True, value=None,
                                      quote=present[key], updated_at=now))
        elif key in denied:
            factors.append(RiskFactor(key=key, label=label, present=False, value=None,
                                      quote=denied[key], updated_at=now))
        else:
            factors.append(RiskFactor(key=key, label=label, present=False, updated_at=now))
    entry = Entry(entry_id="e0", type=EntryType.intake, title="Initial intake",
                  content="(fixture)", created_at=now)
    observations = [
        Observation(key=k, label=BY_KEY[k].label, group=BY_KEY[k].group, unit=BY_KEY[k].unit,
                    value=v, quote=q, entry_id="e0", time_hours=t, recorded_at=now)
        for k, v, t, q in obs
    ]
    return PatientCase(case_id="fixture", profile=PatientProfile(name=None, age=age, sex=sex),
                       risk_factors=factors, entries=[entry], observations=observations)


def mr_shah() -> PatientCase:
    case = _case(
        64, "male",
        present={
            "smoking": "Former smoker with a 30-pack-year history, quit 5 years ago.",
            "diabetes": "Type 2 diabetes mellitus, diagnosed 15 years ago",
            "hypertension": "Hypertension",
            "hyperlipidemia": "Dyslipidemia",
            "family_history_cad": "Father died of myocardial infarction at age 58.",
            "obesity": "Obesity",
            "ckd": "Chronic kidney disease, stage G3b",
            "alcohol_use": "Occasional alcohol consumption.",
            "peripheral_arterial_disease": "Peripheral arterial disease",
        },
        denied={"prior_mi": "He has no known history of myocardial infarction",
                "prior_revascularization": "coronary revascularization"},
        obs=[
            ("systolic_bp", 148.0, 0.0, "Blood pressure 148/92 mmHg"),
            ("diastolic_bp", 92.0, 0.0, "Blood pressure 148/92 mmHg"),
            ("heart_rate", 98.0, 0.0, "Heart rate 98 beats/min"),
            ("respiratory_rate", 24.0, 0.0, "Respiratory rate 24 breaths/min"),
            ("temperature", 36.5, 0.0, "Temperature 36.5 °C"),
            ("spo2", 94.0, 0.0, "SpO2 94% on room air"),
            ("weight", 94.0, 0.0, "Weight 94 kg"),
            ("bmi", 32.5, 0.0, "BMI 32.5 kg/m²"),
            ("hemoglobin", 118.0, 0.0, "Hemoglobin 118 g/L"),
            ("wbc", 10.8, 0.0, "White blood cell count 10.8 × 10⁹/L"),
            ("platelets", 264.0, 0.0, "Platelet count 264 × 10⁹/L"),
            ("sodium", 136.0, 0.0, "Sodium 136 mmol/L"),
            ("potassium", 4.8, 0.0, "Potassium 4.8 mmol/L"),
            ("chloride", 103.0, 0.0, "Chloride 103 mmol/L"),
            ("bicarbonate", 22.0, 0.0, "Bicarbonate 22 mmol/L"),
            ("urea", 13.8, 0.0, "Urea 13.8 mmol/L"),
            ("creatinine", 186.0, 0.0, "Creatinine 186 µmol/L"),
            ("egfr", 34.0, 0.0, "Estimated GFR 34 mL/min/1.73 m²"),
            ("glucose", 12.4, 0.0, "Random blood glucose 12.4 mmol/L"),
            ("magnesium", 0.82, 0.0, "Magnesium 0.82 mmol/L"),
            ("calcium", 2.28, 0.0, "Calcium 2.28 mmol/L"),
            ("albumin", 38.0, 0.0, "Albumin 38 g/L"),
            ("alt", 32.0, 0.0, "ALT 32 U/L"),
            ("ast", 46.0, 0.0, "AST 46 U/L"),
            ("hs_troponin_i", 185.0, 0.0, "High-sensitivity troponin I 185 ng/L"),
            ("nt_probnp", 1240.0, 0.0, "NT-proBNP 1,240 ng/L"),
            ("lactate", 1.8, 0.0, "Lactate 1.8 mmol/L"),
            ("hs_troponin_i", 342.0, 3.0, "Repeat high-sensitivity troponin I at 3 hours: 342 ng/L."),
            ("ecg_t_wave_inversion", True, 0.0, "T-wave inversions and pathological Q waves."),
            ("ecg_q_waves", True, 0.0, "T-wave inversions and pathological Q waves."),
            ("ecg_st_elevation", False, 0.0, "No ST-segment elevation."),
            ("ecg_atrial_fibrillation", False, 0.0, "Normal sinus rhythm at 96 beats/min."),
            ("chest_pain", False, 0.0, "denies chest pain or pressure"),
            ("dyspnea", True, 0.0, "acute onset of shortness of breath"),
            ("diaphoresis", True, 0.0, "profuse sweating"),
            ("nausea_vomiting", True, 0.0, "He reports associated nausea"),
            ("syncope", True, 0.0, "lightheadedness"),
        ],
    )
    c = lambda v, q: CodedItem(value=v, quote=q, entry_id="e0")  # noqa: E731
    case.encounter = Encounter(
        complaints=[ComplaintText(entry_id="e0", text=(
            "Mr. Shah is a 64-year-old man presenting with acute onset of shortness of breath and "
            "profuse sweating that began approximately 3 hours prior to presentation while walking "
            "to his car. He reports associated nausea and lightheadedness but denies chest pain or "
            "pressure. Over the preceding week, he has experienced increasing fatigue and "
            "exertional dyspnea."))],
        comorbidities=[c("Diabetes", "Type 2 diabetes mellitus"),
                       c("Chronic kidney disease", "Chronic kidney disease, stage G3b"),
                       c("Peripheral vascular disease", "Peripheral arterial disease")],
        admission_reasons=[c("Shortness of breath", "Shortness of breath"),
                           c("Sweating", "diaphoresis"), c("Nausea", "nausea"),
                           c("Lightheadedness", "lightheadedness")],
        ecgs=[EcgReading(entry_id="e0", rhythm="Normal sinus", st_segment="Normal",
                         t_wave="Inverted", q_wave="Pathological",
                         quote="Normal sinus rhythm at 96 beats/min. T-wave inversions and "
                               "pathological Q waves. No ST-segment elevation.")],
        imaging=[CodedItem(value="X-ray", quote="Chest X-ray", entry_id="e0")],
    )
    return case


def low_risk_minimal() -> PatientCase:
    """Sparse note: a 35-year-old woman, no history, no labs yet."""
    return _case(35, "female", present={}, denied={"smoking": "Never smoker."}, obs=[])
