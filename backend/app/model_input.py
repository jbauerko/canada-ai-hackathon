"""Write the patient database's raw tables out as the eight CSV tables the Second Look kit reads.

The database already holds each patient's raw data in the models' own schema (app/hdn_schema.py), so this is a plain
dump with no mapping or guessing: NULL becomes an empty cell (unknown), sex becomes M/F, an unknown income quintile
becomes the raw data's "NA". All computed features (lab statistics, first vitals, one-hot ECG, parsed symptoms, text
scores) are derived from these tables by the kit when it scores, never stored.

The encounter number is the patient's source id (the dataset's own id) when it has one, else the patient id, so
results map back to patients through `encounter_to_patient`.
"""
from __future__ import annotations

import csv
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .hdn_schema import ECG_COLUMNS, SEX_CODE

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

# table -> (SELECT list after the patient's encounter number, ORDER BY); every query is scoped by `p.source = ?`
_QUERIES = {
    "comorbidities": ("t.comorbidity", "t.patient_id, t.comorbidity"),
    "admission_reasons": ("t.admission_reason", "t.patient_id, t.admission_reason"),
    "ecg": (f"t.performed_date_time, {', '.join('t.' + c for c in ECG_COLUMNS)}", "t.patient_id, t.performed_date_time, t.id"),
    "vitals": ("t.measurement_time, t.vital_type, t.value, t.unit", "t.patient_id, t.measurement_time, t.id"),
    "labs": ("t.lab_id, t.test_name, t.value, t.unit, t.collection_time, t.result_available_time",
             "t.patient_id, t.collection_time, t.id"),
    "imaging": ("t.order_id, t.modality, t.order_time", "t.patient_id, t.order_time, t.id"),
}


@dataclass
class ExportReport:
    patients: int = 0
    rows: Counter = field(default_factory=Counter)  # rows written per table
    encounter_to_patient: dict[str, str] = field(default_factory=dict)

    def lines(self) -> list[str]:
        return [f"exported {self.patients} patients: " + ", ".join(f"{t} {n}" for t, n in sorted(self.rows.items()))]


def export_tables(conn: sqlite3.Connection, source: str, out_dir: str | Path,
                  limit: int | None = None, *, patient_id: str | None = None) -> ExportReport:
    """Write the kit's eight tables for the patients of `source` that have a raw record (a presentation time)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = ExportReport()
    patient_filter = " AND p.id = ?" if patient_id else ""
    params = (source, patient_id) if patient_id else (source,)
    sql = ("SELECT id, COALESCE(source_ref, id) AS encounter, hospital_num, presentation_time, age, sex, "
           "income_quintile, presenting_complaint FROM patients p WHERE source = ? AND presentation_time IS NOT NULL"
           + patient_filter + " "
           "ORDER BY CAST(source_ref AS INTEGER), encounter" + (" LIMIT ?" if limit else ""))
    patients = conn.execute(sql, (*params, limit) if limit else params).fetchall()
    report.patients = len(patients)
    report.encounter_to_patient = {p["encounter"]: p["id"] for p in patients}
    encounter_of = {p["id"]: p["encounter"] for p in patients}

    files = {name: (out_dir / f"{name}.csv").open("w", newline="", encoding="utf-8") for name in HEADERS}
    try:
        writers = {name: csv.writer(f) for name, f in files.items()}
        for name, writer in writers.items():
            writer.writerow(HEADERS[name])

        def write(table: str, row: list) -> None:
            writers[table].writerow(["" if cell is None else cell for cell in row])
            report.rows[table] += 1

        for p in patients:
            write("encounters", [p["encounter"], p["hospital_num"], p["presentation_time"], p["age"],
                                 SEX_CODE.get(p["sex"]), p["income_quintile"] if p["income_quintile"] else "NA"])
            if p["presenting_complaint"]:
                write("presenting_complaint", [p["encounter"], p["presenting_complaint"]])
        for table, (columns, order) in _QUERIES.items():
            for row in conn.execute(
                f"SELECT t.patient_id, {columns} FROM {table} t JOIN patients p ON p.id = t.patient_id "
                f"WHERE p.source = ? AND p.presentation_time IS NOT NULL{patient_filter} ORDER BY {order}", params):
                if row["patient_id"] in encounter_of:  # honours `limit`
                    write(table, [encounter_of[row["patient_id"]], *tuple(row)[1:]])
    finally:
        for f in files.values():
            f.close()
    return report
