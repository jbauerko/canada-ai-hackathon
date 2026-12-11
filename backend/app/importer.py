"""Import a GEMMI-shaped synthetic cohort (relational CSVs) into the patient database.

Each encounter becomes one patient. The dataset has no names or patient ids, so a patient is labelled
"Synthetic patient <genc_id>" and keyed by (source, genc_id); re-running the import skips patients already present.

The whole import is ONE transaction: a malformed file or a failure partway leaves the database untouched.
Rows that fail validation are dropped and counted, never silently coerced. The ground-truth label files are not
imported: labels are evaluation data, not part of a patient record.

The 10 app risk factors are derived from the recorded comorbidity list, which is a complete checklist in this
dataset. The intake note is rebuilt from the record, and every factor's quote is an exact substring of it, so the
provenance rule holds: a present factor quotes the condition on the list, an absent one quotes the list that
omits it. Factors the dataset does not record (family history, prior MI, obesity, alcohol use) stay unknown.
"""
from __future__ import annotations

import csv
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import config, gemmi_mapping, ml_tool
from .case_store import CaseStore, default_risk_factors
from .schemas import (
    Entry,
    EntryType,
    PatientCase,
    PatientProfile,
    RISK_FACTOR_LABELS,
    RiskAssessment,
    utcnow,
)

REQUIRED_FILES = (
    "encounters", "comorbidities", "admission_reasons", "presenting_complaints",
    "ecg", "vitals", "labs", "imaging_orders",
)
SPLITS = {"train", "val", "test"}
SEX_WORD = {"M": "male", "F": "female"}
# comorbidity on the dataset's list -> the app risk factor it evidences
CONDITION_TO_FACTOR = {
    "current_smoker": "smoking",
    "diabetes": "diabetes",
    "hypertension": "hypertension",
    "hyperlipidemia": "hyperlipidemia",
    "chronic_kidney_disease": "ckd",
}
NAMESPACE = uuid.UUID("6f1c2d0e-7a52-4b6e-9d0b-3f7a5b1c9e42")


@dataclass
class ImportReport:
    source: str
    imported: int = 0
    already_present: int = 0
    backfilled: int = 0  # existing patients that gained their original complaint text
    rejected: list[str] = field(default_factory=list)  # one reason per rejected encounter
    dropped_rows: dict[str, int] = field(default_factory=lambda: defaultdict(int))  # invalid or orphaned source rows
    unmapped: Counter = field(default_factory=Counter)  # (table, value) with no equivalent in the raw schema

    def lines(self) -> list[str]:
        out = [f"source {self.source}: imported {self.imported}, already present {self.already_present} "
               f"({self.backfilled} of them gained their complaint text), rejected encounters {len(self.rejected)}"]
        out += [f"  dropped {n} invalid or orphaned {table} rows" for table, n in sorted(self.dropped_rows.items())]
        by_table: dict[str, Counter] = defaultdict(Counter)
        for (table, value), n in self.unmapped.items():
            by_table[table][value] = n
        out += [f"  {table}: no raw-schema equivalent for " + ", ".join(f"{v!r} x{n}" for v, n in c.most_common())
                for table, c in sorted(by_table.items())]
        out += [f"  rejected: {reason}" for reason in self.rejected[:10]]
        return out


def _read(directory: Path, name: str) -> list[dict[str, str]]:
    path = directory / f"{name}.csv"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found; expected the files {', '.join(REQUIRED_FILES)}")
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def _number(text: str | None) -> float | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value == value and abs(value) != float("inf") else None


def _group(rows: list[dict[str, str]], report: ImportReport, table: str, known: set[str], universe: set[str],
           parse: Callable[[dict[str, str]], tuple | None]) -> dict[str, list[tuple]]:
    """Parse each row into a tuple, keeping rows of selected encounters that pass validation. Rows of encounters
    that exist but were not selected (limit, splits) are ignored; orphans and invalid rows are counted."""
    grouped: dict[str, list[tuple]] = defaultdict(list)
    for row in rows:
        key = (row.get("genc_id") or "").strip()
        if key in universe and key not in known:
            continue
        parsed = parse(row) if key in known else None
        if parsed is None:
            report.dropped_rows[table] += 1
        else:
            grouped[key].append(parsed)
    return grouped


def _hours(row: dict[str, str]) -> float | None:
    hours = _number(row.get("hours_from_admission"))
    return hours if hours is not None and hours >= 0 else None


def _vital(row):
    hours = _hours(row)
    if hours is None:
        return None
    values = [_number(row.get(c)) for c in ("heart_rate", "systolic_bp", "diastolic_bp", "oxygen_saturation",
                                            "respiratory_rate", "temperature_c")]
    heart, sbp, dbp, spo2, resp, temp = values
    ok = all(v is None or v > 0 for v in (heart, sbp, dbp, resp)) and (spo2 is None or 0 <= spo2 <= 100) \
        and (temp is None or 20 <= temp <= 50)
    return (hours, *values) if ok else None


def _lab(row):
    hours, value, name = _hours(row), _number(row.get("value")), (row.get("lab_name") or "").strip()
    return (name, hours, value) if name and hours is not None and value is not None else None


def _ecg(row):
    hours, finding = _hours(row), (row.get("finding") or "").strip()
    return (hours, finding) if finding and hours is not None else None


def _imaging(row):
    hours, order = _hours(row), (row.get("order") or "").strip()
    return (hours, order) if order and hours is not None else None


def intake_note(age: int, sex: str, complaint: str, reason: str, conditions: list[str]) -> tuple[str, str, str]:
    """The note rebuilt from the record, plus the two phrases risk-factor quotes are cut from."""
    who = f"{age}-year-old {sex}"
    listing = ", ".join(c.replace("_", " ") for c in sorted(conditions)) or "none"
    on_record = f"Comorbidities on record: {listing}"
    note = (f"{who}. Presenting complaint: {complaint.strip().rstrip('.')}.\n"
            f"Admission reason: {reason.strip().rstrip('.')}.\n{on_record}.")
    return note, who, on_record


def build_case(genc_id: str, source: str, age: int, sex: str, complaint: str, reason: str,
               conditions: list[str], created_at: datetime) -> PatientCase:
    note, who, on_record = intake_note(age, sex, complaint, reason, conditions)
    factors = {f.key: f for f in default_risk_factors(created_at)}

    def set_factor(key: str, present: bool, value: str | None, quote: str) -> None:
        assert quote in note, f"quote for {key} must be verbatim from the note"
        factors[key] = factors[key].model_copy(
            update={"present": present, "value": value, "quote": quote, "updated_at": created_at})

    set_factor("age_over_65", age > 65, f"{age} years", who)
    for condition, key in CONDITION_TO_FACTOR.items():
        readable = condition.replace("_", " ")
        if condition in conditions:
            set_factor(key, True, readable, readable)
        else:
            set_factor(key, False, None, on_record)
    return PatientCase(
        case_id=uuid.uuid5(NAMESPACE, f"{source}:{genc_id}").hex,
        profile=PatientProfile(name=f"Synthetic patient {genc_id}", age=age, sex=sex),
        risk_factors=[factors[key] for key in RISK_FACTOR_LABELS],
        entries=[Entry(entry_id=uuid.uuid5(NAMESPACE, f"{source}:{genc_id}:intake").hex, type=EntryType.intake,
                       title="Initial intake (imported record)", content=note, language="en",
                       created_at=created_at)],
    )


def import_dataset(
    store: CaseStore,
    directory: str | Path,
    *,
    limit: int | None = None,
    splits: set[str] | None = None,
    assess: Callable[[PatientCase], RiskAssessment] = ml_tool.assess,
) -> ImportReport:
    directory = Path(directory)
    report = ImportReport(source=directory.name)
    tables = {name: _read(directory, name) for name in REQUIRED_FILES}
    wanted = splits or SPLITS
    if not wanted <= SPLITS:
        raise ValueError(f"splits must be among {sorted(SPLITS)}")

    encounters: dict[str, dict] = {}
    for row in tables["encounters"]:
        key = (row.get("genc_id") or "").strip()
        age, hospital, sex = _number(row.get("age")), _number(row.get("hospital_num")), row.get("sex")
        if (row.get("split") or "").strip() not in wanted:
            continue
        if not key or key in encounters:
            report.rejected.append(f"missing or duplicate genc_id {key!r}")
        elif age is None or not 0 <= age <= 130 or age != int(age):
            report.rejected.append(f"{key}: invalid age {row.get('age')!r}")
        elif sex not in SEX_WORD:
            report.rejected.append(f"{key}: invalid sex {sex!r}")
        elif hospital is None or hospital < 1 or hospital != int(hospital):
            report.rejected.append(f"{key}: invalid hospital_num {row.get('hospital_num')!r}")
        else:
            encounters[key] = {"age": int(age), "sex": SEX_WORD[sex], "hospital": int(hospital)}
        if limit is not None and len(encounters) >= limit:
            break
    known = set(encounters)
    universe = {(r.get("genc_id") or "").strip() for r in tables["encounters"]}

    def by_encounter(name: str, column: str) -> dict[str, str]:
        return {(r.get("genc_id") or "").strip(): (r.get(column) or "").strip() for r in tables[name]}

    complaints = by_encounter("presenting_complaints", "complaint_text")
    reasons = by_encounter("admission_reasons", "reason")
    conditions: dict[str, list[str]] = defaultdict(list)
    for row in tables["comorbidities"]:
        key, condition = (row.get("genc_id") or "").strip(), (row.get("condition") or "").strip()
        if key in universe and key not in known:
            continue
        if key in known and condition:
            if condition not in conditions[key]:
                conditions[key].append(condition)
        else:
            report.dropped_rows["comorbidities"] += 1
    vitals = _group(tables["vitals"], report, "vitals", known, universe, _vital)
    labs = _group(tables["labs"], report, "labs", known, universe, _lab)
    ecgs = _group(tables["ecg"], report, "ecg", known, universe, _ecg)
    imaging = _group(tables["imaging_orders"], report, "imaging_orders", known, universe, _imaging)

    now = utcnow()
    with store.bulk_write() as conn:
        existing = store.imported_refs(conn, report.source)
        for key, info in encounters.items():
            if key in existing:
                report.already_present += 1
                if complaints.get(key):
                    report.backfilled += conn.execute(
                        "UPDATE patients SET presenting_complaint = ? "
                        "WHERE source = ? AND source_ref = ? AND presenting_complaint IS NULL",
                        (complaints[key], report.source, key)).rowcount
                continue
            if not complaints.get(key) or not reasons.get(key):
                report.rejected.append(f"{key}: missing presenting complaint or admission reason")
                continue
            case = build_case(key, report.source, info["age"], info["sex"], complaints[key], reasons[key],
                              conditions[key], now)
            # Stamp the assessment with the import time so every imported patient shares one timestamp.
            case = case.model_copy(update={"risk": assess(case).model_copy(update={"assessed_at": now})})
            raw = gemmi_mapping.to_raw(
                key, conditions=conditions[key], reason=reasons[key], ecgs=ecgs[key], vitals=vitals[key],
                labs=labs[key], imaging=imaging[key], dropped=report.unmapped)
            # Single-hospital system: the CSV's hospital_num is validated for
            # dataset shape but never persisted — every patient is the one hospital.
            store.insert_imported(
                conn, case, created_at=now, source=report.source, source_ref=key, hospital_num=config.HOSPITAL_NUM,
                admission_reason=reasons[key], presenting_complaint=complaints[key], raw=raw)
            report.imported += 1
    return report
