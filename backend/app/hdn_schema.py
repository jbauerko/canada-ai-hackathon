"""The raw patient-data schema the Second Look models were trained on (the HDN tables), as vocabularies and a record type.

A patient's RAW data is stored in the database in exactly this shape: encounters (hospital, presentation time, age,
sex, income quintile), comorbidities, admission reasons, the presenting complaint, ECGs, vitals, labs and imaging, with
the same category values and units. Everything the models consume beyond that (lab statistics, first vitals, one-hot
ECG, parsed symptoms, text scores) is COMPUTED from the raw tables by the kit at scoring time and never stored;
only the resulting predictions are.

The database enforces these vocabularies with CHECK constraints (migration 3). The constraint lists are frozen
there; tests assert they equal the ones below, so a vocabulary change has to ship as a new migration.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

COMORBIDITIES = (
    "AIDS/HIV", "Cerebrovascular disease", "Chronic kidney disease", "Chronic pulmonary disease, including COPD",
    "Congestive heart failure", "Dementia", "Diabetes", "Hemiplegia or paraplegia", "Malignancy",
    "Mild liver disease", "Moderate or severe liver disease", "Peptic ulcer disease", "Peripheral vascular disease",
    "Rheumatic/connective-tissue disease",
)
ADMISSION_REASONS = (
    "Abdominal pain", "Chest discomfort", "Chills", "Cough", "Diarrhea", "Fatigue or weakness", "Feeling feverish",
    "Heartburn", "Leg swelling", "Lightheadedness", "Nausea", "Palpitations", "Reduced exercise tolerance",
    "Reduced urine output", "Shortness of breath", "Sweating", "Vomiting",
)
ECG_VALUES = {
    "rhythm": ("Atrial fibrillation", "Normal sinus", "Sinus bradycardia", "Sinus tachycardia"),
    "st_segment": ("Depression", "Elevation", "Normal"),
    "t_wave": ("Inverted", "Nonspecific abnormality", "Normal", "Peaked"),
    "q_wave": ("Normal", "Pathological"),
    "affected_region": ("Anterior", "Diffuse", "Inferior", "Lateral", "None"),
    "conduction_abnormality": ("LBBB", "None", "RBBB"),
}
ECG_COLUMNS = tuple(ECG_VALUES)
IMAGING_MODALITIES = ("CT", "Echocardiography", "MRI", "Ultrasound", "X-ray")
LAB_UNITS = {  # test name -> its one unit
    "High-sensitivity troponin I": "ng/L",
    "creatinine": "umol/L",
    "glucose": "mmol/L",
    "haemoglobin": "g/L",
    "potassium": "mmol/L",
    "sodium": "mmol/L",
    "urea": "mmol/L",
    "wbc": "10^9/L",
}
VITAL_UNITS = {  # vital type -> its one unit
    "dbp": "mmHg",
    "hr": "bpm",
    "respiratory_rate": "breaths/min",
    "sbp": "mmHg",
    "temperature": "°C",
}
SEX_CODE = {"male": "M", "female": "F"}  # the app stores "male"/"female"; the raw tables use M/F
HOSPITALS = (1, 2, 3, 4, 5)

TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")  # ISO-8601 UTC, to the second


@dataclass
class RawRecord:
    """One patient's raw clinical data, shaped like the HDN tables (the complaint lives on the patient row)."""
    presentation_time: str | None = None
    income_quintile: int | None = None  # None is the raw data's "NA"
    comorbidities: list[str] = field(default_factory=list)
    admission_reasons: list[str] = field(default_factory=list)
    # each ECG: (performed_date_time, {column: value}); columns left out are unknown (stored NULL, never "Normal")
    ecgs: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    vitals: list[tuple[str, str, float, str]] = field(default_factory=list)  # (time, vital_type, value, unit)
    labs: list[tuple[str, str, float, str, str, str]] = field(default_factory=list)
    # ^ (lab_id, test_name, value, unit, collection_time, result_available_time)
    imaging: list[tuple[str, str, str]] = field(default_factory=list)  # (order_id, modality, order_time)

    def validate(self) -> None:
        """Reject anything outside the model's vocabulary before it reaches the database."""
        def need(ok: bool, what: str) -> None:
            if not ok:
                raise ValueError(f"not in the raw schema: {what}")

        def stamp(value: str) -> bool:
            return bool(TIMESTAMP.match(value))

        need(self.presentation_time is None or stamp(self.presentation_time), f"presentation_time {self.presentation_time!r}")
        need(self.income_quintile is None or 1 <= self.income_quintile <= 5, f"income_quintile {self.income_quintile!r}")
        for c in self.comorbidities:
            need(c in COMORBIDITIES, f"comorbidity {c!r}")
        for r in self.admission_reasons:
            need(r in ADMISSION_REASONS, f"admission reason {r!r}")
        for when, columns in self.ecgs:
            need(stamp(when), f"ECG time {when!r}")
            for column, value in columns.items():
                need(column in ECG_VALUES and value in ECG_VALUES[column], f"ECG {column}={value!r}")
        for when, vital, value, unit in self.vitals:
            need(stamp(when) and VITAL_UNITS.get(vital) == unit, f"vital {vital!r} in {unit!r} at {when!r}")
        for _, test, value, unit, collected, resulted in self.labs:
            need(LAB_UNITS.get(test) == unit, f"lab {test!r} in {unit!r}")
            need(stamp(collected) and stamp(resulted) and resulted >= collected, f"lab times {collected!r}/{resulted!r}")
        for _, modality, when in self.imaging:
            need(modality in IMAGING_MODALITIES and stamp(when), f"imaging {modality!r} at {when!r}")
