"""Seed the local patient database with realistic data for UI testing (offline — no Cohere calls).

From backend/:
  python scripts/seed.py
  python scripts/seed.py --db /tmp/try.sqlite3

Two kinds of patients, each written exactly the way the app writes it:
- "app" patients through CaseStore.create_case / add_entry — the same code path as POST /cases
  and POST /cases/{id}/entries, with hand-built Extraction objects whose quotes are verbatim
  substrings of the notes (what agent.extract would return with the real model).
- imported-style patients through importer.build_case + CaseStore.insert_imported — the same
  path as import_synthetic.py, carrying the "seed_demo" source, a hospital number and a
  structured clinical record (vitals, labs, ECG, imaging).

Idempotent and resumable: a patient is skipped when its intake note is already in the database
(and an imported one when its source_ref is), and a follow-up entry when its exact text is
already on that patient's timeline.
"""
from __future__ import annotations

import argparse
import sys
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app import config, db, gemmi_mapping, ml_tool  # noqa: E402
from app.case_store import CaseStore  # noqa: E402
from app.importer import build_case  # noqa: E402
from app.schemas import (  # noqa: E402
    Entry,
    EntryType,
    ExtractedFactor,
    Extraction,
    PatientProfile,
    utcnow,
)

SEED_SOURCE = "seed_demo"


def f(key: str, present: bool, value: str | None = None, quote: str | None = None) -> ExtractedFactor:
    return ExtractedFactor(key=key, present=present, value=value, quote=quote)


@dataclass
class FollowUp:
    type: EntryType
    title: str
    content: str
    language: str = "en"
    factors: list[ExtractedFactor] = field(default_factory=list)
    hours_after: float = 3.0  # placed this long after the intake entry


@dataclass
class AppSeed:
    """One clinician-created patient: profile + intake note + extraction + follow-up entries."""
    name: str | None
    age: int | None
    sex: str | None
    note: str
    factors: list[ExtractedFactor]
    language: str = "en"
    days_ago: int = 1
    followups: list[FollowUp] = field(default_factory=list)


# --------------------------------------------------------------------------
# Hand-written cases. Every factor quote must be a verbatim substring of its
# note; the validation pass below enforces that before anything is written.
# --------------------------------------------------------------------------

HENRI = AppSeed(
    name="Henri Lavoie", age=72, sex="male", days_ago=2,
    note=(
        "Henri Lavoie, 72-year-old male, brought in by his wife with two hours of central chest "
        "pressure radiating to the left arm, sweating and nausea. History: myocardial infarction "
        "in 2019 with a drug-eluting stent to the LAD. Hypertension for 15 years, on perindopril "
        "8 mg. Type 2 diabetes on metformin 1000 mg twice daily, HbA1c 8.2%. Former smoker, 30 "
        "pack-years, quit in 2012. LDL cholesterol 3.9 mmol/L on atorvastatin 40 mg. Chronic "
        "kidney disease stage 3, creatinine 132 µmol/L. Father died of a heart attack at 60. "
        "No alcohol use."
    ),
    factors=[
        f("age_over_65", True, "72 years", "72-year-old male"),
        f("prior_mi", True, "MI 2019, stent to LAD", "myocardial infarction in 2019 with a drug-eluting stent to the LAD"),
        f("hypertension", True, "15 years, on perindopril", "Hypertension for 15 years, on perindopril 8 mg"),
        f("diabetes", True, "type 2 diabetes, HbA1c 8.2%", "Type 2 diabetes on metformin 1000 mg twice daily, HbA1c 8.2%"),
        f("smoking", True, "30 pack-years, quit 2012", "Former smoker, 30 pack-years, quit in 2012"),
        f("hyperlipidemia", True, "LDL 3.9 mmol/L on atorvastatin", "LDL cholesterol 3.9 mmol/L on atorvastatin 40 mg"),
        f("ckd", True, "CKD stage 3", "Chronic kidney disease stage 3, creatinine 132 µmol/L"),
        f("family_history_cad", True, "Father, MI at 60", "Father died of a heart attack at 60"),
        f("alcohol_use", False, "denied", "No alcohol use"),
    ],
    followups=[
        FollowUp(
            type=EntryType.lab, title="Serial high-sensitivity troponin", hours_after=3,
            content=(
                "High-sensitivity troponin T: 14 ng/L at 02:10, 16 ng/L at 05:10. Reference "
                "< 22 ng/L; no significant delta. Hemoglobin 141 g/L, creatinine 129 µmol/L, "
                "glucose 9.8 mmol/L."
            ),
        ),
        FollowUp(
            type=EntryType.diagnostic, title="12-lead ECG", hours_after=4,
            content=(
                "12-lead ECG at 02:15: sinus rhythm 88 bpm, no ST elevation. Q waves in V1-V2 "
                "with T-wave inversions V2-V4 consistent with the old anterior infarct. No acute "
                "changes."
            ),
        ),
        FollowUp(
            type=EntryType.visit, title="Cardiology consultation", hours_after=20,
            content=(
                "Cardiology consultation: pain settled after sublingual nitroglycerin. Plan: "
                "continue aspirin and atorvastatin, add clopidogrel loading. Admission to the "
                "cardiology ward for observation and risk stratification. Obesity noted on exam: "
                "BMI 32, weight 94 kg."
            ),
            factors=[f("obesity", True, "BMI 32", "Obesity noted on exam: BMI 32, weight 94 kg")],
        ),
    ],
)

MARGUERITE = AppSeed(
    name="Marguerite Bélanger", age=58, sex="female", days_ago=1,
    note=(
        "Marguerite Bélanger, 58-year-old female, referred from the walk-in clinic with recurrent "
        "episodes of chest tightness on exertion over the past two weeks, each lasting five "
        "minutes and relieved by rest. Hypertension diagnosed four years ago, treated with "
        "amlodipine 5 mg. Current smoker, half a pack per day since age 24. Fasting glucose 5.1 "
        "mmol/L last month; no diabetes. Mother had breast cancer; no early cardiac disease in "
        "the family. No alcohol use."
    ),
    factors=[
        f("age_over_65", False, None, "58-year-old female"),
        f("hypertension", True, "4 years, on amlodipine", "Hypertension diagnosed four years ago, treated with amlodipine 5 mg"),
        f("smoking", True, "half a pack per day", "Current smoker, half a pack per day since age 24"),
        f("diabetes", False, "fasting glucose 5.1 mmol/L", "Fasting glucose 5.1 mmol/L last month; no diabetes"),
        f("family_history_cad", False, "denied", "no early cardiac disease in the family"),
        f("alcohol_use", False, "denied", "No alcohol use"),
    ],
    followups=[
        FollowUp(
            type=EntryType.lab, title="Fasting lipid panel", hours_after=26,
            content=(
                "Fasting lipid panel: total cholesterol 6.1 mmol/L, LDL 4.1 mmol/L, HDL 1.3 "
                "mmol/L, triglycerides 1.6 mmol/L. Non-HDL 4.8 mmol/L."
            ),
            factors=[f("hyperlipidemia", True, "LDL 4.1 mmol/L", "LDL 4.1 mmol/L")],
        ),
    ],
)

TYLER = AppSeed(
    name="Tyler O'Neill", age=41, sex="male", days_ago=4,
    note=(
        "Tyler O'Neill, 41-year-old male, seen for atypical chest pain with exercise, sharp and "
        "localized under the left ribs, worse with twisting. No hypertension, no diabetes, no "
        "high cholesterol — blood pressure today 118/76, fasting lipids normal in September. "
        "Never smoked. No medications. Plays soccer twice a week. Father and mother alive and well."
    ),
    factors=[
        f("age_over_65", False, None, "41-year-old male"),
        f("hypertension", False, "BP 118/76", "No hypertension"),
        f("diabetes", False, None, "no diabetes"),
        f("hyperlipidemia", False, "fasting lipids normal", "fasting lipids normal in September"),
        f("smoking", False, "denied", "Never smoked"),
    ],
)

CELINE = AppSeed(
    name="Céline Tremblay", age=66, sex="female", days_ago=3, language="fr",
    note=(
        "Madame Céline Tremblay, femme de 66 ans, admise pour douleur thoracique atypique apparue "
        "au repos depuis deux jours. Hypertension connue depuis dix ans, traitée par losartan. "
        "Hyperlipidémie sous rosuvastatine 10 mg. Non-fumeuse depuis 2005, environ 20 "
        "années-paquets avant l'arrêt. Diabète de type 2 diagnostiqué en 2021, HbA1c 7.4%. Pas "
        "d'antécédent personnel d'infarctus. Aucune consommation d'alcool."
    ),
    factors=[
        f("age_over_65", True, "66 ans", "femme de 66 ans"),
        f("hypertension", True, "10 ans, sous losartan", "Hypertension connue depuis dix ans, traitée par losartan"),
        f("hyperlipidemia", True, "sous rosuvastatine 10 mg", "Hyperlipidémie sous rosuvastatine 10 mg"),
        f("smoking", False, "ancienne fumeuse, ~20 années-paquets", "Non-fumeuse depuis 2005, environ 20 années-paquets avant l'arrêt"),
        f("diabetes", True, "type 2, HbA1c 7.4%", "Diabète de type 2 diagnostiqué en 2021, HbA1c 7.4%"),
        f("prior_mi", False, "nié", "Pas d'antécédent personnel d'infarctus"),
        f("alcohol_use", False, "niée", "Aucune consommation d'alcool"),
    ],
    followups=[
        FollowUp(
            type=EntryType.visit, title="Évaluation en salle d'urgence", hours_after=6, language="fr",
            content=(
                "Examen à 06h30 : tension 154/88, pouls 92/min, SpO2 96% à l'air ambiant. Douleur "
                "régressive. Troponine élevée attendue sous 2 heures. Le patient décrit des "
                "antécédents familiaux : son frère a eu un infarctus à 55 ans. Admission en "
                "observation pour la nuit."
            ),
            factors=[f("family_history_cad", True, "Frère, infarctus à 55 ans", "son frère a eu un infarctus à 55 ans")],
        ),
    ],
)

UNREGISTERED = AppSeed(
    name=None, age=None, sex=None, days_ago=0,
    note=(
        "Patient arrived by ambulance with central chest pain for one hour, sweaty. No "
        "identification available; registration to follow. Unable to give history; no family "
        "present. Medications unknown."
    ),
    factors=[],
)

APP_PATIENTS = [HENRI, MARGUERITE, TYLER, CELINE, UNREGISTERED]


@dataclass
class ImportedSeed:
    """One synthetic-cohort patient, as import_synthetic.py would write it."""
    genc_id: str
    age: int
    sex: str
    complaint: str
    reason: str
    conditions: list[str]
    hospital_num: int
    vitals: list[tuple] = field(default_factory=list)
    labs: list[tuple] = field(default_factory=list)
    ecgs: list[tuple] = field(default_factory=list)
    imaging: list[tuple] = field(default_factory=list)


IMPORTED_PATIENTS = [
    ImportedSeed(
        genc_id="SEED-0001", age=69, sex="male", hospital_num=1,
        complaint="crushing substernal chest pain for 90 minutes",
        reason="suspected acute coronary syndrome",
        conditions=["hypertension", "diabetes", "current_smoker"],
        vitals=[
            (0.0, 96, 158, 94, 96, 20, 36.8),
            (2.0, 88, 142, 86, 97, 18, 36.7),
        ],
        labs=[
            ("troponin_i_ng_l", 0.0, 41.0),
            ("troponin_i_ng_l", 3.0, 89.0),
            ("glucose_mmol_l", 0.0, 11.2),
            ("creatinine_umol_l", 1.0, 118.0),
        ],
        ecgs=[(0.5, "ST elevation")],  # the raw ECG schema has no leads or rates
        imaging=[(1.5, "chest_xray")],
    ),
    ImportedSeed(
        genc_id="SEED-0002", age=54, sex="female", hospital_num=1,
        complaint="intermittent chest pressure with exertion for three days",
        reason="atypical chest pain, rule out ACS",
        conditions=["hyperlipidemia"],
        vitals=[(0.0, 78, 132, 82, 98, 16, 36.6)],
        labs=[("ldl_mmol_l", 0.0, 4.3), ("hemoglobin_g_l", 0.5, 134.0)],
        ecgs=[(1.0, "non-specific ST changes")],
    ),
]


# --------------------------------------------------------------------------
# Validation: provenance must hold before anything is written.
# --------------------------------------------------------------------------

def validate() -> None:
    problems: list[str] = []
    for seed in APP_PATIENTS:
        for factor in seed.factors:
            if factor.quote is not None and factor.quote not in seed.note:
                problems.append(f"{seed.name or 'unnamed'}: intake quote not verbatim: {factor.quote!r}")
            if factor.present and not (factor.quote or "").strip():
                problems.append(f"{seed.name or 'unnamed'}: present factor {factor.key} without a quote")
        for followup in seed.followups:
            for factor in followup.factors:
                if factor.quote is not None and factor.quote not in followup.content:
                    problems.append(f"{seed.name or 'unnamed'}: follow-up quote not verbatim: {factor.quote!r}")
    if problems:
        raise SystemExit("Invalid seed data:\n  " + "\n  ".join(problems))


# --------------------------------------------------------------------------
# Idempotency probes (read-only, on the same short-lived-connection pattern).
# --------------------------------------------------------------------------

def _patient_with_intake(path: str, note: str) -> str | None:
    conn = db.connect(path)
    try:
        row = conn.execute(
            "SELECT patient_id FROM entries WHERE type = 'intake' AND content = ?", (note,)
        ).fetchone()
        return row[0] if row is not None else None
    finally:
        conn.close()


def _entry_text_exists(path: str, case_id: str, content: str) -> bool:
    conn = db.connect(path)
    try:
        row = conn.execute(
            "SELECT 1 FROM entries WHERE patient_id = ? AND content = ?", (case_id, content)
        ).fetchone()
        return row is not None
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Seeding: app patients through the public write paths the API itself uses.
# --------------------------------------------------------------------------

def seed_app_patient(store: CaseStore, path: str, seed: AppSeed) -> tuple[str, str]:
    case_id = _patient_with_intake(path, seed.note)
    if case_id is not None:
        return case_id, "already present"

    intake_at = utcnow() - timedelta(days=seed.days_ago)
    intake = Entry(
        entry_id=uuid.uuid4().hex,
        type=EntryType.intake,
        title="Initial intake",
        content=seed.note,
        created_at=intake_at,
    )
    extraction = Extraction(
        name=seed.name, age=seed.age, sex=seed.sex, language=seed.language, risk_factors=seed.factors
    )
    case = store.create_case(
        PatientProfile(name=seed.name, age=seed.age, sex=seed.sex), intake, extraction, ml_tool.assess
    )
    return case.case_id, "created"


def seed_followup(store: CaseStore, path: str, case_id: str, intake_days_ago: int, followup: FollowUp) -> str:
    if _entry_text_exists(path, case_id, followup.content):
        return "already present"
    created_at = utcnow() - timedelta(days=intake_days_ago) + timedelta(hours=followup.hours_after)
    entry = Entry(
        entry_id=uuid.uuid4().hex,
        type=followup.type,
        title=followup.title,
        content=followup.content,
        created_at=created_at,
    )
    store.add_entry(
        case_id, entry, Extraction(language=followup.language, risk_factors=followup.factors), ml_tool.assess
    )
    return "added"


def seed_imported(store: CaseStore, seed: ImportedSeed) -> str:
    now = utcnow()
    with store.bulk_write() as conn:
        if seed.genc_id in store.imported_refs(conn, SEED_SOURCE):
            return "already present"
        case = build_case(seed.genc_id, SEED_SOURCE, seed.age, seed.sex, seed.complaint, seed.reason,
                          seed.conditions, now)
        case = case.model_copy(update={"risk": ml_tool.assess(case)})
        # The record is stored in the models' own raw schema (app/hdn_schema.py); values with no counterpart in the
        # models' vocabulary are left out of it, exactly as import_synthetic.py does.
        raw = gemmi_mapping.to_raw(
            seed.genc_id, conditions=seed.conditions, reason=seed.reason, ecgs=seed.ecgs, vitals=seed.vitals,
            labs=seed.labs, imaging=seed.imaging, dropped=Counter())
        store.insert_imported(
            conn, case, created_at=now, source=SEED_SOURCE, source_ref=seed.genc_id,
            hospital_num=seed.hospital_num, admission_reason=seed.reason,
            presenting_complaint=seed.complaint, raw=raw,
        )
    return "created"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=Path(config.BATCH_DATABASE_PATH),
                        help="database file to seed (default: patients.sqlite3 or DATABASE_PATH)")
    args = parser.parse_args()

    validate()
    store = CaseStore(str(args.db))
    path = str(args.db)
    print(f"Database {args.db} at schema v{store.init()}")

    for seed in APP_PATIENTS:
        case_id, status = seed_app_patient(store, path, seed)
        label = seed.name or "Unknown patient"
        print(f"  {label}: {status} ({case_id[:8]})")
        for followup in seed.followups:
            print(f"    follow-up {followup.title!r}: {seed_followup(store, path, case_id, seed.days_ago, followup)}")

    for seed in IMPORTED_PATIENTS:
        print(f"  Synthetic patient {seed.genc_id}: {seed_imported(store, seed)}")

    print(f"Seeded {path}; the UI now lists patients with varied risk, quotes, timelines and languages.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
