"""Build a demo patient database from a gemSim simulation, to show the models working over time.

The data is NOT clinically accurate and says nothing about real performance. gemSim draws its variables
independently of each other, and it has no vitals, ECG, troponin or presenting complaint, so those come from a small
seeded "early presentation" layer written here. Provenance, by field:

  gemSim            hospital, age, sex, admission time (= presentation), haemoglobin and sodium results that fall
                    in the first 6 h, CT/MRI/ultrasound orders in the first 6 h, comorbidities (gemSim's random
                    ICD-10 codes mapped to Charlson categories; "prior MI" has no official category and is dropped)
  this script       complaint text, admission reason, vitals, ECG, troponin, creatinine/urea/glucose/potassium/wbc,
                    chest X-ray and echo orders, income quintile, and the outcome label

The synthetic layer assigns each patient one of a few presentations (typical and atypical MI, non-cardiac chest
pain, a chronic-troponin mimic, heart-failure dyspnoea, other admissions) with an age/sex-dependent MI probability. That
is what makes scores move as results arrive: troponin is drawn about an hour in and resulted about 40-60 minutes
later, a repeat ECG may appear at 2-3 h, vitals are repeated. The label is the assigned presentation, kept in a
labels file beside the raw data and never in the database.

The patients go in their own database file, so the app's main database is untouched. Use it with
  DATABASE_PATH=<db> uvicorn app.main:app

From backend/:
  .venv/bin/python scripts/make_gemsim_cohort.py --rebuild
  .venv/bin/python scripts/score_patients.py --db <db> --source gemsim_demo --labels-dir <raw dir> --as-of <grid>
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app.case_store import CaseStore, default_risk_factors  # noqa: E402
from app.hdn_schema import RawRecord  # noqa: E402
from app.importer import build_case  # noqa: E402
from app.schemas import RISK_FACTOR_LABELS, utcnow  # noqa: E402
from app import ml_tool  # noqa: E402

SOURCE = "gemsim_demo"
DEFAULT_RAW = BACKEND / "model" / "output" / "gemsim_raw"
DEFAULT_DB = BACKEND / "data" / "gemsim_demo.sqlite3"
GRID = tuple(h / 4 for h in range(25))  # every 15 minutes, 0 to 6 h: the cutoffs the demo scores and the slider uses
WINDOW_H = 6.0

CHARLSON = {"chf": "Congestive heart failure", "pvd": "Peripheral vascular disease", "cevd": "Cerebrovascular disease",
            "dementia": "Dementia", "cpd": "Chronic pulmonary disease, including COPD",
            "rheumd": "Rheumatic/connective-tissue disease", "pud": "Peptic ulcer disease",
            "mld": "Mild liver disease", "diab": "Diabetes", "diabwc": "Diabetes", "hp": "Hemiplegia or paraplegia",
            "rend": "Chronic kidney disease", "canc": "Malignancy", "metacanc": "Malignancy",
            "msld": "Moderate or severe liver disease", "aids": "AIDS/HIV"}  # "mi" has no official counterpart
# the two comorbidities the app's risk-factor panel can state from a record
FACTOR_CONDITION = {"Diabetes": "diabetes", "Chronic kidney disease": "chronic_kidney_disease"}
UNKNOWN_FACTORS = ("smoking", "hypertension", "hyperlipidemia")  # nothing in the gemSim record speaks to these

PRESENTATIONS = ("stemi", "nstemi", "atypical_mi", "noncardiac_chest", "chronic_troponin", "hf_dyspnea", "other")
COMPLAINTS = {
    "stemi": ["crushing central chest pain for the last {h} hours, radiating to the {r}, with diaphoresis and nausea",
              "severe chest pressure for {h} hours radiating to the {r}, with sweating and shortness of breath"],
    "nstemi": ["central chest tightness on and off for {h} hours, radiating to the {r}, with nausea",
               "chest pressure that comes with exertion and has become persistent over {h} hours, with sweating"],
    "atypical_mi": ["shortness of breath and sweating since this morning",
                    "sudden fainting episode with epigastric discomfort and nausea",
                    "profound fatigue and weakness with lightheadedness for a day",
                    "new confusion with shortness of breath and nausea"],
    "noncardiac_chest": ["sharp stabbing chest pain that worsens with deep breathing, reproducible on palpation, no sweats",
                         "burning retrosternal pain after spicy meals, relieved by antacids",
                         "left-sided chest pain after lifting groceries, worse with movement, no sweats"],
    "chronic_troponin": ["chest tightness and shortness of breath with leg swelling for several days",
                         "ongoing shortness of breath and fatigue with leg swelling"],
    "hf_dyspnea": ["worsening shortness of breath and leg swelling for a week",
                   "shortness of breath on exertion for one week"],
    "other": ["productive cough with fever for three days", "urinary frequency and burning for two days",
              "abdominal pain with loose stools since yesterday", "fall at home, unable to mobilize, hip pain on movement",
              "acute confusion with poor intake, from a nursing home", "black stools and lightheadedness for two days"],
}
REASONS = {
    "stemi": ["Chest discomfort"], "nstemi": ["Chest discomfort"],
    "atypical_mi": ["Shortness of breath", "Fatigue or weakness", "Lightheadedness", "Nausea"],
    "noncardiac_chest": ["Chest discomfort", "Heartburn"], "chronic_troponin": ["Shortness of breath", "Leg swelling"],
    "hf_dyspnea": ["Shortness of breath", "Leg swelling", "Reduced exercise tolerance"],
    "other": ["Cough", "Feeling feverish", "Chills", "Abdominal pain", "Diarrhea", "Vomiting", "Fatigue or weakness",
              "Lightheadedness"],
}
ECG_DEFAULT = {"rhythm": "Normal sinus", "st_segment": "Normal", "t_wave": "Normal", "q_wave": "Normal",
               "affected_region": "None", "conduction_abnormality": "None"}
ECG_ORDERED = {"stemi": .95, "nstemi": .95, "atypical_mi": .7, "noncardiac_chest": .8, "chronic_troponin": .9,
               "hf_dyspnea": .6, "other": .3}
TROPONIN_ORDERED = {"stemi": .98, "nstemi": .98, "atypical_mi": .9, "noncardiac_chest": .8, "chronic_troponin": .95,
                    "hf_dyspnea": .6, "other": .15}
LAB_UNITS = {"creatinine": "umol/L", "urea": "mmol/L", "glucose": "mmol/L", "potassium": "mmol/L", "wbc": "10^9/L",
             "haemoglobin": "g/L", "sodium": "mmol/L"}


@dataclass
class Patient:
    genc_id: int
    age: int
    sex: str  # "male" | "female"
    hospital: int
    presentation: str
    complaint: str
    reason: str
    conditions: list[str]
    raw: RawRecord
    label: int


def clock(start: datetime, hours: float) -> str:
    return (start + timedelta(seconds=round(hours * 3600))).strftime("%Y-%m-%dT%H:%M:%SZ")


def choose(rng: np.random.Generator, options):
    return options[int(rng.integers(len(options)))]


def pick_presentation(rng: np.random.Generator, age: int, male: bool) -> str:
    p_mi = 1 / (1 + np.exp(-(-2.0 + 0.035 * (age - 65) + 0.3 * male)))
    if rng.random() < p_mi:
        return rng.choice(["stemi", "nstemi", "atypical_mi"], p=[.3, .45, .25])
    return rng.choice(["noncardiac_chest", "chronic_troponin", "hf_dyspnea", "other"], p=[.10, .05, .07, .78])


def vitals_for(rng, presentation: str) -> list[tuple[float, str, float, str]]:
    mi = presentation in ("stemi", "nstemi", "atypical_mi")
    hr = rng.normal(90 if mi else 80, 15)
    sbp = rng.normal(138 if presentation != "atypical_mi" else 118, 22)
    rr, temp = rng.normal(19 if mi or presentation == "hf_dyspnea" else 17, 3), rng.normal(36.8, .35)
    times = [0.0]
    for p, lo, hi in ((.95, .7, 1.5), (.85, 2.2, 3.6), (.5, 4.2, 5.6)):
        if rng.random() < p:
            times.append(float(rng.uniform(lo, hi)))
    rows = []
    for t in times:
        sbp_t, hr_t = sbp + rng.normal(0, 6), hr + rng.normal(0, 5)
        values = {"hr": hr_t, "sbp": sbp_t, "dbp": 0.55 * sbp_t + rng.normal(0, 5), "respiratory_rate": rr + rng.normal(0, 1.5),
                  "temperature": temp + rng.normal(0, .15)}
        units = {"hr": "bpm", "sbp": "mmHg", "dbp": "mmHg", "respiratory_rate": "breaths/min", "temperature": "°C"}
        rows += [(t, k, round(float(max(v, 1.0)), 1), units[k]) for k, v in values.items()]
    return rows


def ecgs_for(rng, presentation: str) -> list[tuple[float, dict]]:
    if rng.random() >= ECG_ORDERED[presentation]:
        return []
    region = lambda *r: choose(rng, r)
    first_t = float(rng.uniform(0.1, 0.7))
    normal, nonspecific = {}, {"t_wave": "Nonspecific abnormality"}
    depression = {"st_segment": "Depression", "affected_region": region("Anterior", "Lateral", "Inferior", "Diffuse")}
    inversion = {"t_wave": "Inverted", "affected_region": region("Anterior", "Lateral", "Inferior")}
    if presentation == "stemi":
        first = {"st_segment": "Elevation", "affected_region": region("Anterior", "Inferior", "Lateral"),
                 "rhythm": choose(rng, ["Normal sinus", "Sinus tachycardia"])}
        repeat = None
    elif presentation == "nstemi":
        first = choose(rng, [depression, inversion, normal, nonspecific])
        repeat = choose(rng, [depression, inversion]) if first in (normal, nonspecific) and rng.random() < .7 else None
    elif presentation == "atypical_mi":
        first = choose(rng, [depression, inversion, normal, normal])
        repeat = choose(rng, [depression, inversion]) if first is normal and rng.random() < .3 else None
    elif presentation == "chronic_troponin":
        first, repeat = choose(rng, [{"conduction_abnormality": "LBBB"}, nonspecific, {"rhythm": "Atrial fibrillation"}]), None
    elif presentation == "noncardiac_chest":
        first, repeat = (nonspecific if rng.random() < .15 else normal), None
    else:
        first = choose(rng, [normal] * 8 + [{"rhythm": "Atrial fibrillation"}, nonspecific])
        repeat = None
    out = [(first_t, {**ECG_DEFAULT, **first})]
    if repeat is not None:
        out.append((float(rng.uniform(2.0, 3.5)), {**ECG_DEFAULT, **repeat}))
    return out


def troponin_for(rng, presentation: str) -> list[tuple[float, float, float]]:
    """(collected, resulted, ng/L) draws."""
    if rng.random() >= TROPONIN_ORDERED[presentation]:
        return []
    t = float(rng.uniform(0.5, 1.3))
    gaps = [float(rng.uniform(1.8, 3.2)), float(rng.uniform(2.5, 3.5))]
    times = [t, t + gaps[0]] + ([t + gaps[0] + gaps[1]] if rng.random() < .4 else [])
    times = [x for x in times if x <= 5.8]
    if presentation in ("stemi", "nstemi", "atypical_mi"):
        v = [float(rng.lognormal(np.log(60 if presentation == "stemi" else 22), .6))]
        for _ in times[1:]:
            v.append(v[-1] * float(rng.uniform(1.8, 5)) + float(rng.uniform(10, 80)))
    elif presentation == "chronic_troponin":
        base = float(rng.lognormal(np.log(45), .4))
        v = [base * float(rng.uniform(.9, 1.1)) for _ in times]
    else:
        base = float(rng.lognormal(np.log(5), .6))
        v = [base * float(rng.uniform(.85, 1.15)) for _ in times]
    return [(c, c + float(rng.uniform(.65, 1.0)), round(min(x, 20000.0), 1)) for c, x in zip(times, v)]


def panel_for(rng, presentation: str, has_ckd: bool, has_diabetes: bool) -> list[tuple[float, float, str, float]]:
    if rng.random() >= .92:
        return []
    c = float(rng.uniform(.3, 1.2))
    r = c + float(rng.uniform(.5, 1.0))
    creat = rng.normal(190 if has_ckd else 88, 40 if has_ckd else 18)
    values = {"creatinine": creat, "urea": .04 * creat + 1.5 + rng.normal(0, 1), "glucose": rng.normal(9 if has_diabetes else 6.4, 1.6),
              "potassium": rng.normal(4.2, .4), "wbc": rng.normal(14 if presentation == "other" else 8.5, 2.8)}
    return [(c, r, name, round(float(max(v, .1)), 1)) for name, v in values.items()]


def build_patients(raw_dir: Path, seed: int) -> tuple[list[Patient], Counter]:
    admissions = pd.read_csv(raw_dir / "admdad.csv")
    labs = pd.read_csv(raw_dir / "lab.csv")
    radiology = pd.read_csv(raw_dir / "radiology.csv")
    charlson = pd.read_csv(raw_dir / "charlson.csv")
    notes: Counter = Counter()

    start_of = {r.genc_id: pd.Timestamp(r.admission_date_time, tz="UTC").to_pydatetime() for r in admissions.itertuples()}

    def hours(frame, column):
        return (pd.to_datetime(frame[column], utc=True) - frame.genc_id.map(lambda g: start_of[g])).dt.total_seconds() / 3600

    labs = labs.assign(h=hours(labs, "collection_date_time"), value=pd.to_numeric(labs.result_value, errors="coerce"))
    # tell the two gemSim tests apart by their values (haemoglobin ~100-160 g/L, sodium ~135-145 mmol/L), not by code
    med = labs.groupby("test_type_mapped_omop").value.median()
    haemoglobin_code = med.idxmin()
    notes["gemsim lab rows before admission or after 6 h (not used)"] = int(((labs.h < 0) | (labs.h > WINDOW_H)).sum())
    labs = labs[(labs.h >= 0) & (labs.h <= WINDOW_H) & labs.value.notna()]
    radiology = radiology.assign(h=hours(radiology, "ordered_date_time"))
    radiology = radiology[(radiology.h >= 0) & (radiology.h <= WINDOW_H)]
    conditions = charlson.assign(name=charlson.category.map(CHARLSON)).dropna(subset=["name"]).groupby("genc_id").name.agg(
        lambda s: sorted(set(s)))
    notes["gemsim 'prior MI' comorbidity flags (no official category; dropped)"] = int((charlson.category == "mi").sum())
    labs_by, radiology_by = labs.groupby("genc_id"), radiology.groupby("genc_id")

    patients = []
    for a in admissions.itertuples():
        if a.gender not in ("M", "F"):
            notes[f"patients with gender {a.gender!r} (not representable; skipped)"] += 1
            continue
        rng = np.random.default_rng([seed, int(a.genc_id)])
        start = start_of[a.genc_id]
        names = conditions.get(a.genc_id, [])
        presentation = str(pick_presentation(rng, int(a.age), a.gender == "M"))
        raw = RawRecord(presentation_time=clock(start, 0), income_quintile=None if rng.random() < .03 else int(rng.integers(1, 6)),
                        comorbidities=list(names))
        reason = choose(rng, REASONS[presentation])
        raw.admission_reasons.append(reason)
        text = choose(rng, COMPLAINTS[presentation]).format(h=int(rng.integers(1, 9)), r=choose(rng, ["left arm", "jaw", "back", "left shoulder"]))
        for t, kind, value, unit in vitals_for(rng, presentation):
            raw.vitals.append((clock(start, t), kind, value, unit))
        for t, fields in ecgs_for(rng, presentation):
            raw.ecgs.append((clock(start, t), fields))
        n = 0

        def lab(test, value, collected, resulted):
            nonlocal n
            n += 1
            raw.labs.append((f"{a.genc_id}-lab-{n}", test, value, LAB_UNITS.get(test, "ng/L"), clock(start, collected), clock(start, resulted)))

        for c, r, value in troponin_for(rng, presentation):
            lab("High-sensitivity troponin I", value, c, r)
        for c, r, name, value in panel_for(rng, presentation, "Chronic kidney disease" in names, "Diabetes" in names):
            lab(name, value, c, r)
        if a.genc_id in labs_by.groups:  # gemSim's own haemoglobin and sodium results
            for g in labs_by.get_group(a.genc_id).itertuples():
                lab("haemoglobin" if g.test_type_mapped_omop == haemoglobin_code else "sodium", round(float(g.value), 1), g.h, g.h)
        m = 0
        for h, modality in ((float(rng.uniform(.3, 2.0)), "X-ray") if presentation != "other" or rng.random() < .5 else (None, None),
                            (float(rng.uniform(3.0, 5.5)), "Echocardiography") if presentation in ("stemi", "nstemi", "chronic_troponin") and rng.random() < .3 else (None, None)):
            if h is not None:
                m += 1
                raw.imaging.append((f"{a.genc_id}-img-{m}", modality, clock(start, h)))
        if a.genc_id in radiology_by.groups:  # gemSim's own radiology orders
            for g in radiology_by.get_group(a.genc_id).itertuples():
                m += 1
                raw.imaging.append((f"{a.genc_id}-img-{m}", g.modality_mapped, clock(start, g.h)))
        raw.validate()
        patients.append(Patient(int(a.genc_id), int(a.age), "male" if a.gender == "M" else "female", int(a.hospital_num),
                                presentation, text, reason, names, raw, int(presentation in ("stemi", "nstemi", "atypical_mi"))))
    return patients, notes


def to_case(p: Patient, created_at: datetime):
    named = [FACTOR_CONDITION.get(c, c) for c in p.conditions]
    case = build_case(str(p.genc_id), SOURCE, p.age, p.sex, p.complaint, p.reason, named, created_at)
    # build_case reads a recorded comorbidity list as a complete checklist; gemSim's list is not, so facts the list
    # cannot establish stay unknown instead of being recorded as absent
    unknown = {f.key: f for f in default_risk_factors(created_at)}
    factors = [unknown[f.key] if f.key in UNKNOWN_FACTORS else f for f in case.risk_factors]
    case = case.model_copy(update={"risk_factors": factors, "profile": case.profile.model_copy(update={"name": f"gemSim patient {p.genc_id}"})})
    return case.model_copy(update={"risk": ml_tool.assess(case).model_copy(update={"assessed_at": created_at})})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raw", type=Path, default=DEFAULT_RAW, help="folder for gemSim's CSVs and the label file")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--n", type=int, default=600, help="encounters to simulate")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--rlib", type=Path, help="R library holding gemSim (sets R_LIBS_USER)")
    parser.add_argument("--rebuild", action="store_true", help="delete the demo database first")
    args = parser.parse_args()

    if not (args.raw / "admdad.csv").exists():
        env = {**os.environ, **({"R_LIBS_USER": str(args.rlib)} if args.rlib else {})}
        subprocess.run(["Rscript", str(BACKEND / "scripts" / "gemsim_export.R"), str(args.raw), str(args.n), str(args.seed)],
                       check=True, env=env)
    patients, notes = build_patients(args.raw, args.seed)

    if args.rebuild:
        for suffix in ("", "-wal", "-shm"):
            Path(f"{args.db}{suffix}").unlink(missing_ok=True)
    store = CaseStore(str(args.db))
    print(f"database {args.db} at schema v{store.init()}")
    now = utcnow()
    with store.bulk_write() as conn:
        existing = store.imported_refs(conn, SOURCE)
        for p in patients:
            if str(p.genc_id) in existing:
                continue
            store.insert_imported(conn, to_case(p, now), created_at=now, source=SOURCE, source_ref=str(p.genc_id),
                                  hospital_num=p.hospital, admission_reason=p.reason, presenting_complaint=p.complaint, raw=p.raw)

    labels = args.raw / "labels_train.csv"  # the evaluation reader's file name; outcomes stay out of the database
    with labels.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["genc_id", "mi_6h"])
        writer.writerows((p.genc_id, p.label) for p in patients)

    print(f"{len(patients)} patients; presentations: {dict(Counter(p.presentation for p in patients))}")
    print(f"MI (label 1): {sum(p.label for p in patients)} ({np.mean([p.label for p in patients]):.1%}); labels in {labels}")
    share = lambda f: f"{np.mean([bool(f(p)) for p in patients]):.0%}"
    print("patients with: troponin " + share(lambda p: any(x[1] == 'High-sensitivity troponin I' for x in p.raw.labs)) +
          ", ECG " + share(lambda p: p.raw.ecgs) + ", gemSim haemoglobin/sodium " +
          share(lambda p: any(x[1] in ('haemoglobin', 'sodium') for x in p.raw.labs)) +
          ", gemSim radiology " + share(lambda p: any(x[1] in ('CT', 'MRI', 'Ultrasound') for x in p.raw.imaging)) +
          ", a comorbidity " + share(lambda p: p.raw.comorbidities))
    for what, count in sorted(notes.items()):
        print(f"  {what}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
