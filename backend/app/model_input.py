"""Reshape the patient database's structured record into the eight relational tables the Second Look models read.

The models were trained on a different schema (HDN encounter tables, with category vocabularies learned from that
data), so a patient record cannot be fed in as is. This module maps each field to the model's vocabulary and drops,
and counts, everything that has no real equivalent. Nothing is guessed:

- Comorbidities and admission reasons keep only values with a clear counterpart in the model's vocabulary.
- The source ECG is ONE finding per record, while the model's ECG has six columns. A finding fills only the column it
  states; the other columns stay empty (unknown), never "normal".
- Oxygen saturation, which the model does not use, is dropped. Sodium and urea, which the source lacks, stay missing.
- income_quintile is not recorded, so it stays empty. Presentation time is not recorded either; every patient is
  given the same fixed time and all other times are offsets from it, which is all the models use.
- A lab's result time is taken to equal its recorded time (the source has a single time per lab).
"""
from __future__ import annotations

import csv
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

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
ECG = {  # source finding -> the one model column it states
    "normal sinus rhythm": ("rhythm", "Normal sinus"),
    "atrial fibrillation": ("rhythm", "Atrial fibrillation"),
    "ST elevation": ("st_segment", "Elevation"),
    "ST depression": ("st_segment", "Depression"),
    "T-wave inversion": ("t_wave", "Inverted"),
    "non-specific ST changes": ("t_wave", "Nonspecific abnormality"),
    "left bundle branch block": ("conduction_abnormality", "LBBB"),
}
ECG_COLUMNS = ("rhythm", "st_segment", "t_wave", "q_wave", "affected_region", "conduction_abnormality")
LAB = {  # source name -> (model test name, unit)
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
VITAL = {  # source column -> (model vital type, unit); oxygen_saturation is intentionally absent
    "heart_rate": ("hr", "bpm"),
    "systolic_bp": ("sbp", "mmHg"),
    "diastolic_bp": ("dbp", "mmHg"),
    "respiratory_rate": ("respiratory_rate", "breaths/min"),
    "temperature_c": ("temperature", "°C"),
}

HEADERS = {
    "encounters": ["encounter_num", "hospital_num", "presentation_time", "age", "sex", "income_quintile"],
    "comorbidities": ["encounter_num", "comorbidity"],
    "admission_reasons": ["encounter_num", "admission_reason"],
    "presenting_complaint": ["encounter_num", "complaint_text"],
    "ecg": ["encounter_num", "performed_date_time", *ECG_COLUMNS],
    "vitals": ["encounter_num", "measurement_time", "vital_type", "value", "unit"],
    "labs": ["encounter_num", "lab_id", "test_name", "value", "unit", "collection_time", "result_available_time"],
    "imaging": ["encounter_num", "order_id", "modality", "order_time"],
}
SEX = {"male": "M", "female": "F"}


@dataclass
class ExportReport:
    patients: int = 0
    rows: Counter = field(default_factory=Counter)  # rows written per table
    dropped: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))  # table -> value -> count
    encounter_to_patient: dict[str, str] = field(default_factory=dict)

    def lines(self) -> list[str]:
        out = [f"exported {self.patients} patients: " + ", ".join(f"{t} {n}" for t, n in sorted(self.rows.items()))]
        for table, counts in sorted(self.dropped.items()):
            out.append(f"  {table}: no model equivalent for " + ", ".join(
                f"{value!r} x{n}" for value, n in counts.most_common()))
        return out


def stamp(hours: float) -> str:
    """Timestamp `hours` after the fixed presentation time, to the second."""
    return (PRESENTATION + timedelta(seconds=round(hours * 3600))).strftime("%Y-%m-%dT%H:%M:%SZ")


def export_tables(conn: sqlite3.Connection, source: str, out_dir: str | Path, limit: int | None = None) -> ExportReport:
    """Write the model's eight tables for every patient imported from `source`. The encounter number is the
    dataset's own id, so results map back to patients through `encounter_to_patient`."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = ExportReport()
    patients = conn.execute(
        "SELECT id, source_ref, hospital_num, age, sex, admission_reason, presenting_complaint FROM patients "
        "WHERE source = ? ORDER BY CAST(source_ref AS INTEGER), source_ref" + (" LIMIT ?" if limit else ""),
        (source, limit) if limit else (source,),
    ).fetchall()
    report.patients = len(patients)
    report.encounter_to_patient = {p["source_ref"]: p["id"] for p in patients}
    by_id = {p["id"]: p["source_ref"] for p in patients}

    files = {name: (out_dir / f"{name}.csv").open("w", newline="", encoding="utf-8") for name in HEADERS}
    try:
        writers = {name: csv.writer(f) for name, f in files.items()}
        for name, writer in writers.items():
            writer.writerow(HEADERS[name])

        def write(table: str, *row) -> None:
            writers[table].writerow(row)
            report.rows[table] += 1

        for p in patients:
            enc = p["source_ref"]
            write("encounters", enc, p["hospital_num"], stamp(0), p["age"], SEX.get(p["sex"], ""), "")
            if p["presenting_complaint"]:
                write("presenting_complaint", enc, p["presenting_complaint"])
            reason = p["admission_reason"]
            if reason in ADMISSION_REASON:
                write("admission_reasons", enc, ADMISSION_REASON[reason])
            elif reason:
                report.dropped["admission_reasons"][reason] += 1

        def rows_for(sql: str):
            for row in conn.execute(sql, (source,)):
                if row["patient_id"] in by_id:
                    yield by_id[row["patient_id"]], row

        for enc, row in rows_for("SELECT c.* FROM patient_conditions c JOIN patients p ON p.id = c.patient_id "
                                 "WHERE p.source = ? ORDER BY c.patient_id, c.condition"):
            if row["condition"] in COMORBIDITY:
                write("comorbidities", enc, COMORBIDITY[row["condition"]])
            else:
                report.dropped["comorbidities"][row["condition"]] += 1

        for enc, row in rows_for("SELECT e.* FROM ecg_findings e JOIN patients p ON p.id = e.patient_id "
                                 "WHERE p.source = ? ORDER BY e.patient_id, e.hours_from_admission, e.id"):
            if row["finding"] not in ECG:
                report.dropped["ecg"][row["finding"]] += 1
                continue
            column, value = ECG[row["finding"]]
            write("ecg", enc, stamp(row["hours_from_admission"]), *[value if c == column else "" for c in ECG_COLUMNS])

        for enc, row in rows_for("SELECT v.* FROM vitals v JOIN patients p ON p.id = v.patient_id "
                                 "WHERE p.source = ? ORDER BY v.patient_id, v.hours_from_admission, v.id"):
            for column, (vital_type, unit) in VITAL.items():
                if row[column] is not None:
                    write("vitals", enc, stamp(row["hours_from_admission"]), vital_type, row[column], unit)

        counter: Counter = Counter()
        for enc, row in rows_for("SELECT l.* FROM lab_results l JOIN patients p ON p.id = l.patient_id "
                                 "WHERE p.source = ? ORDER BY l.patient_id, l.hours_from_admission, l.id"):
            if row["lab_name"] not in LAB:
                report.dropped["labs"][row["lab_name"]] += 1
                continue
            name, unit = LAB[row["lab_name"]]
            counter[enc] += 1
            when = stamp(row["hours_from_admission"])  # the source has one time per lab: collection = result
            write("labs", enc, f"{enc}-lab-{counter[enc]}", name, row["value"], unit, when, when)

        counter = Counter()
        for enc, row in rows_for("SELECT i.* FROM imaging_orders i JOIN patients p ON p.id = i.patient_id "
                                 "WHERE p.source = ? ORDER BY i.patient_id, i.hours_from_admission, i.id"):
            if row["order_name"] not in IMAGING:
                report.dropped["imaging"][row["order_name"]] += 1
                continue
            counter[enc] += 1
            write("imaging", enc, f"{enc}-img-{counter[enc]}", IMAGING[row["order_name"]],
                  stamp(row["hours_from_admission"]))
    finally:
        for f in files.values():
            f.close()
    return report
