"""Rebuild a GEMMI-shaped synthetic cohort in the official challenge schema, then cut it into patient snapshots.

The official generator is not public ("simulation code available upon request"), so this does not reproduce it. It
re-expresses an existing cohort (genc_id, finding, lab_name, ...) in the official tables and columns, and adds
seeded filler wherever the models would otherwise see an input missing for everyone.

Written under --out:
  official/{train,validation,test}/   the eight tables + labels.csv per split, checked against the official schema
  scenarios/<profile>/h<hour>/        ALL encounters as they would look <hour> hours after presentation, with the
                                      profile's data missing; one folder per (profile, hour)
  manifest.csv                        what each scenario actually contains

A snapshot keeps only rows whose time is <= the hour (a lab counts once collected AND resulted). Missingness is drawn
once per (encounter, data group) and reused across hours, so a test dropped at hour 0 stays dropped at hour 6.

Filler (label-independent, --no-filler to skip): income quintile, sodium and urea. The cohort has none of them, so
without filler every model input built from them is NaN for everyone. Sodium ~ N(139, 3); urea tracks creatinine.

Assumptions (the cohort cannot say): a normal-sinus-rhythm finding is a fully normal tracing; any other finding sets
the field it names, every other field takes its normal value, and a region is drawn at random for ST and T findings.
Cohort comorbidities and admission reasons with no counterpart in the official lists are dropped, not renamed.
Lab results are available --turnaround hours after collection (default 0).

From backend/:
  .venv/bin/python scripts/make_scenarios.py --data /path/to/cohort
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

BACKEND = Path(__file__).resolve().parent.parent
BASE = pd.Timestamp("2025-01-01")
STAMP = "%Y-%m-%dT%H:%M:%SZ"
SPLIT_DIR = {"train": "train", "val": "validation", "test": "test"}

COMORBIDITY = {"chronic_kidney_disease": "Chronic kidney disease", "copd": "Chronic pulmonary disease, including COPD",
               "heart_failure": "Congestive heart failure", "dementia": "Dementia", "diabetes": "Diabetes"}
REASON = {"chest pain -- rule out ACS": "Chest discomfort", "dyspnea": "Shortness of breath",
          "abdominal pain -- rule out GI cause": "Abdominal pain", "acute abdomen -- surgical consult": "Abdominal pain",
          "presyncope": "Lightheadedness", "syncope -- workup": "Lightheadedness",
          "bilateral leg edema -- heart failure workup": "Leg swelling", "community-acquired pneumonia -- rule out": "Cough",
          "failure to cope -- medical workup": "Fatigue or weakness"}
IMAGING = {"chest_xray": "X-ray", "ct_head": "CT", "ct_chest": "CT", "echo": "Echocardiography",
           "abdominal_ultrasound": "Ultrasound"}
LABS = {"troponin_i_ng_l": ("High-sensitivity troponin I", "ng/L"), "creatinine_umol_l": ("creatinine", "umol/L"),
        "wbc_10e9_l": ("wbc", "10^9/L"), "glucose_mmol_l": ("glucose", "mmol/L"),
        "hemoglobin_g_l": ("haemoglobin", "g/L"), "potassium_mmol_l": ("potassium", "mmol/L")}
VITALS = {"heart_rate": ("hr", "bpm"), "systolic_bp": ("sbp", "mmHg"), "diastolic_bp": ("dbp", "mmHg"),
          "respiratory_rate": ("respiratory_rate", "breaths/min"), "temperature_c": ("temperature", "°C")}
ECG_COLUMNS = ["rhythm", "st_segment", "t_wave", "q_wave", "affected_region", "conduction_abnormality"]
ECG_NORMAL = dict(zip(ECG_COLUMNS, ["Normal sinus", "Normal", "Normal", "Normal", "None", "None"]))
ECG_FINDING = {  # field set, plus the regions to draw from when the finding localises
    "normal sinus rhythm": ({}, None), "atrial fibrillation": ({"rhythm": "Atrial fibrillation"}, None),
    "left bundle branch block": ({"conduction_abnormality": "LBBB"}, None),
    "non-specific ST changes": ({"t_wave": "Nonspecific abnormality"}, None),
    "ST elevation": ({"st_segment": "Elevation"}, ("Anterior", "Inferior", "Lateral")),
    "ST depression": ({"st_segment": "Depression"}, ("Anterior", "Inferior", "Lateral", "Diffuse")),
    "T-wave inversion": ({"t_wave": "Inverted"}, ("Anterior", "Inferior", "Lateral")),
}

# Probability that an encounter loses a data group, on top of what the cohort never recorded.
GROUPS = ("troponin", "ecg", "labs", "vitals", "comorbidities", "complaint", "reason", "imaging")
PROFILES = {
    "none": {},
    "light": dict(troponin=.15, ecg=.15, labs=.05, vitals=.05, comorbidities=.10, complaint=.05, reason=.05, imaging=.05),
    # the training-time dropout the models were fitted against (suite.DROP_PROBS; its lab rate applies to both lab groups)
    "moderate": dict(troponin=.30, ecg=.30, labs=.30, vitals=.10, comorbidities=.20, complaint=.10, reason=.10, imaging=.10),
    "heavy": dict(troponin=.60, ecg=.60, labs=.60, vitals=.20, comorbidities=.40, complaint=.20, reason=.20, imaging=.20),
    "no_troponin": dict(troponin=1.), "no_ecg": dict(ecg=1.), "no_troponin_ecg": dict(troponin=1., ecg=1.),
}
HOURS = (0., 1., 3., 6.)

# The official schema (from the challenge's schema listing): columns in order, allowed categories, units.
SCHEMA = {
    "admission_reasons": ["encounter_num", "admission_reason"],
    "comorbidities": ["encounter_num", "comorbidity"],
    "ecg": ["encounter_num", "performed_date_time", *ECG_COLUMNS],
    "encounters": ["encounter_num", "hospital_num", "presentation_time", "age", "sex", "income_quintile"],
    "imaging": ["encounter_num", "order_id", "modality", "order_time"],
    "labs": ["encounter_num", "lab_id", "test_name", "value", "unit", "collection_time", "result_available_time"],
    "presenting_complaint": ["encounter_num", "complaint_text"],
    "vitals": ["encounter_num", "measurement_time", "vital_type", "value", "unit"],
    "labels": ["encounter_num", "label"],
}
ALLOWED = {
    ("admission_reasons", "admission_reason"): {
        "Abdominal pain", "Chest discomfort", "Chills", "Cough", "Diarrhea", "Fatigue or weakness", "Feeling feverish",
        "Heartburn", "Leg swelling", "Lightheadedness", "Nausea", "Palpitations", "Reduced exercise tolerance",
        "Reduced urine output", "Shortness of breath", "Sweating", "Vomiting"},
    ("comorbidities", "comorbidity"): {
        "AIDS/HIV", "Cerebrovascular disease", "Chronic kidney disease", "Chronic pulmonary disease, including COPD",
        "Congestive heart failure", "Dementia", "Diabetes", "Hemiplegia or paraplegia", "Malignancy",
        "Mild liver disease", "Moderate or severe liver disease", "Peptic ulcer disease", "Peripheral vascular disease",
        "Rheumatic/connective-tissue disease"},
    ("ecg", "rhythm"): {"Atrial fibrillation", "Normal sinus", "Sinus bradycardia", "Sinus tachycardia"},
    ("ecg", "st_segment"): {"Depression", "Elevation", "Normal"},
    ("ecg", "t_wave"): {"Inverted", "Nonspecific abnormality", "Normal", "Peaked"},
    ("ecg", "q_wave"): {"Normal", "Pathological"},
    ("ecg", "affected_region"): {"Anterior", "Diffuse", "Inferior", "Lateral", "None"},
    ("ecg", "conduction_abnormality"): {"LBBB", "None", "RBBB"},
    ("encounters", "hospital_num"): {"1", "2", "3", "4", "5"}, ("encounters", "sex"): {"F", "M"},
    ("encounters", "income_quintile"): {"1", "2", "3", "4", "5", "NA"},
    ("imaging", "modality"): {"CT", "Echocardiography", "MRI", "Ultrasound", "X-ray"},
}
UNITS = {("labs", "High-sensitivity troponin I"): "ng/L", ("labs", "creatinine"): "umol/L",
         ("labs", "glucose"): "mmol/L", ("labs", "haemoglobin"): "g/L", ("labs", "potassium"): "mmol/L",
         ("labs", "sodium"): "mmol/L", ("labs", "urea"): "mmol/L", ("labs", "wbc"): "10^9/L",
         ("vitals", "dbp"): "mmHg", ("vitals", "hr"): "bpm", ("vitals", "respiratory_rate"): "breaths/min",
         ("vitals", "sbp"): "mmHg", ("vitals", "temperature"): "°C"}
MEASURE = {"labs": "test_name", "vitals": "vital_type"}
TIME_COLUMNS = {"ecg": ("performed_date_time",), "encounters": ("presentation_time",), "imaging": ("order_time",),
                "labs": ("collection_time", "result_available_time"), "vitals": ("measurement_time",)}


def build(source: Path, seed: int = 7, filler: bool = True, turnaround: float = 0.) -> dict:
    """The whole cohort as official-schema tables. Rows carry hidden hour columns (_t, _tr) for snapshotting."""
    read = lambda name: pd.read_csv(source / f"{name}.csv")
    rng = np.random.default_rng(seed)
    enc = read("encounters").sort_values("genc_id").reset_index(drop=True)
    start = pd.Series(BASE + pd.to_timedelta(np.arange(len(enc)) * 23, unit="m"), index=enc.genc_id)

    def stamp(ids, hours):
        moment = start.loc[ids].to_numpy() + pd.to_timedelta(np.round(np.asarray(hours) * 3600), unit="s")
        return pd.DatetimeIndex(moment).strftime(STAMP).to_numpy()

    quintile = rng.integers(1, 6, len(enc)).astype(str)
    quintile[rng.random(len(enc)) < .03] = "NA"
    tables = {"encounters": pd.DataFrame({
        "encounter_num": enc.genc_id, "hospital_num": enc.hospital_num, "presentation_time": start.to_numpy().astype("datetime64[s]"),
        "age": enc.age, "sex": enc.sex, "income_quintile": quintile if filler else "NA"})}
    tables["encounters"]["presentation_time"] = pd.DatetimeIndex(tables["encounters"].presentation_time).strftime(STAMP)

    comorb = read("comorbidities")
    comorb = comorb[comorb.condition.isin(COMORBIDITY)]
    tables["comorbidities"] = pd.DataFrame({"encounter_num": comorb.genc_id, "comorbidity": comorb.condition.map(COMORBIDITY)})
    reason = read("admission_reasons")
    reason = reason[reason.reason.isin(REASON)]
    tables["admission_reasons"] = pd.DataFrame({"encounter_num": reason.genc_id, "admission_reason": reason.reason.map(REASON)})
    complaint = read("presenting_complaints")
    tables["presenting_complaint"] = pd.DataFrame({"encounter_num": complaint.genc_id, "complaint_text": complaint.complaint_text})

    ecg = read("ecg")
    rows = []
    for key, finding, hours in zip(ecg.genc_id, ecg.finding, ecg.hours_from_admission):
        fields, regions = ECG_FINDING[finding]
        row = {**ECG_NORMAL, **fields}
        if regions:
            row["affected_region"] = regions[rng.integers(len(regions))]
        rows.append(row)
    tables["ecg"] = pd.concat([pd.DataFrame({"encounter_num": ecg.genc_id.to_numpy(),
                                             "performed_date_time": stamp(ecg.genc_id, ecg.hours_from_admission),
                                             "_t": ecg.hours_from_admission.to_numpy()}),
                               pd.DataFrame(rows, columns=ECG_COLUMNS)], axis=1)

    vitals = read("vitals").melt(id_vars=["genc_id", "hours_from_admission"], value_vars=list(VITALS),
                                 var_name="column", value_name="value").dropna(subset=["value"])
    tables["vitals"] = pd.DataFrame({
        "encounter_num": vitals.genc_id.to_numpy(), "measurement_time": stamp(vitals.genc_id, vitals.hours_from_admission),
        "vital_type": vitals.column.map(lambda c: VITALS[c][0]).to_numpy(), "value": vitals.value.to_numpy(),
        "unit": vitals.column.map(lambda c: VITALS[c][1]).to_numpy(), "_t": vitals.hours_from_admission.to_numpy()})

    labs = read("labs")
    out = pd.DataFrame({"encounter_num": labs.genc_id, "test_name": labs.lab_name.map(lambda n: LABS[n][0]),
                        "value": labs.value, "unit": labs.lab_name.map(lambda n: LABS[n][1]), "_t": labs.hours_from_admission})
    if filler:  # a panel drawn with the creatinine
        panel = out[out.test_name == "creatinine"]
        sodium = np.clip(rng.normal(139, 3, len(panel)), 120, 155).round(0)
        urea = np.clip(.04 * panel.value.to_numpy() + 1.5 + rng.normal(0, 1, len(panel)), 1.5, None).round(1)
        out = pd.concat([out, panel.assign(test_name="sodium", value=sodium), panel.assign(test_name="urea", value=urea)])
        out["unit"] = [UNITS[("labs", n)] for n in out.test_name]
    out = out.sort_values(["encounter_num", "_t"], kind="stable").reset_index(drop=True)
    out["_tr"] = out._t + turnaround
    out.insert(1, "lab_id", [f"L{i}" for i in range(len(out))])
    out["collection_time"] = stamp(out.encounter_num, out._t)
    out["result_available_time"] = stamp(out.encounter_num, out._tr)
    tables["labs"] = out

    imaging = read("imaging_orders")
    tables["imaging"] = pd.DataFrame({
        "encounter_num": imaging.genc_id.to_numpy(), "order_id": [f"I{i}" for i in range(len(imaging))],
        "modality": imaging.order.map(IMAGING).to_numpy(), "order_time": stamp(imaging.genc_id, imaging.hours_from_admission),
        "_t": imaging.hours_from_admission.to_numpy()})
    return tables


def labels_of(source: Path) -> pd.Series:
    frames = [pd.read_csv(source / name) for name in ("labels_train.csv", "labels_val.csv", "labels_test_HOLDOUT.csv")]
    return pd.concat(frames).set_index("genc_id").mi_6h.sort_index()


def snapshot(tables: dict, profile: dict, hour: float, draws: pd.DataFrame) -> dict:
    """The encounters as of `hour`, with each group lost for the encounters whose draw falls under its probability."""
    lost = {g: set(draws.index[draws[g] < profile.get(g, 0.)]) for g in GROUPS}
    out = {"encounters": tables["encounters"], "presenting_complaint": tables["presenting_complaint"]}
    keep = lambda name, drop: tables[name][~tables[name].encounter_num.isin(drop)]
    out["presenting_complaint"] = keep("presenting_complaint", lost["complaint"])
    out["comorbidities"] = keep("comorbidities", lost["comorbidities"])
    out["admission_reasons"] = keep("admission_reasons", lost["reason"])
    out["ecg"] = keep("ecg", lost["ecg"]).query("_t <= @hour")
    out["vitals"] = keep("vitals", lost["vitals"]).query("_t <= @hour")
    out["imaging"] = keep("imaging", lost["imaging"]).query("_t <= @hour")
    labs = tables["labs"]
    troponin = labs.test_name == "High-sensitivity troponin I"
    gone = (troponin & labs.encounter_num.isin(lost["troponin"])) | (~troponin & labs.encounter_num.isin(lost["labs"]))
    out["labs"] = labs[~gone].query("_t <= @hour and _tr <= @hour")
    return out


def write(tables: dict, directory: Path, labels: pd.Series, ids=None) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, columns in SCHEMA.items():
        if name == "labels":
            frame = pd.DataFrame({"encounter_num": labels.index, "label": labels.to_numpy()})
        else:
            frame = tables[name]
        if ids is not None:
            frame = frame[frame.encounter_num.isin(ids)]
        frame[columns].to_csv(directory / f"{name}.csv", index=False)


def validate(directory: Path) -> list[str]:
    """Problems found comparing a folder to the official schema (empty when it matches)."""
    problems = []
    ids = None
    for name, columns in SCHEMA.items():
        path = directory / f"{name}.csv"
        if not path.exists():
            problems.append(f"{name}.csv missing")
            continue
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        if list(frame.columns) != columns:
            problems.append(f"{name}: columns {list(frame.columns)} != {columns}")
            continue
        if name == "encounters":
            ids = set(frame.encounter_num)
            if frame.encounter_num.duplicated().any():
                problems.append("encounters: duplicate encounter_num")
        elif ids is not None and not set(frame.encounter_num) <= ids:
            problems.append(f"{name}: encounter_num not in encounters")
        for (table, column), allowed in ALLOWED.items():
            if table == name and not set(frame[column]) <= allowed:
                problems.append(f"{name}.{column}: unexpected {sorted(set(frame[column]) - allowed)[:5]}")
        for column in TIME_COLUMNS.get(name, ()):
            if pd.to_datetime(frame[column], errors="coerce", utc=True).isna().any():
                problems.append(f"{name}.{column}: unparseable timestamps")
        if name in MEASURE:
            pairs = set(zip(frame[MEASURE[name]], frame.unit))
            bad = {p for p in pairs if UNITS.get((name, p[0])) != p[1]}
            if bad:
                problems.append(f"{name}: measurement/unit pairs not in schema {sorted(bad)[:4]}")
            if pd.to_numeric(frame.value, errors="coerce").isna().any():
                problems.append(f"{name}: non-numeric value")
        if name == "labels" and not set(frame.label) <= {"0", "1"}:
            problems.append("labels: not binary")
    return problems


def describe(tables: dict, profile: str, hour: float, n: int) -> dict:
    share = lambda frame: frame.encounter_num.nunique() / n
    trop = tables["labs"][tables["labs"].test_name == "High-sensitivity troponin I"]
    other = tables["labs"][tables["labs"].test_name != "High-sensitivity troponin I"]
    return {"profile": profile, "hour": hour, "encounters": n, "with_troponin": share(trop), "with_ecg": share(tables["ecg"]),
            "with_other_labs": share(other), "with_vitals": share(tables["vitals"]),
            "with_comorbidities": share(tables["comorbidities"]), "with_complaint": share(tables["presenting_complaint"]),
            "with_reason": share(tables["admission_reasons"]), "with_imaging": share(tables["imaging"]),
            "vital_rows": len(tables["vitals"]), "lab_rows": len(tables["labs"])}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True, help="source cohort folder (genc_id schema)")
    parser.add_argument("--out", type=Path, default=BACKEND / "model" / "output" / "official_cohort",
                        help="output folder (under model/output, which is gitignored)")
    parser.add_argument("--hours", type=float, nargs="+", default=HOURS)
    parser.add_argument("--profiles", nargs="+", choices=list(PROFILES), default=list(PROFILES))
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--no-filler", action="store_true", help="leave income, sodium and urea unknown")
    parser.add_argument("--turnaround", type=float, default=0., help="hours from lab collection to result")
    args = parser.parse_args()

    tables = build(args.data, args.seed, filler=not args.no_filler, turnaround=args.turnaround)
    labels = labels_of(args.data)
    labels.index = labels.index.rename("encounter_num")
    ids = tables["encounters"].encounter_num
    if set(labels.index) != set(ids):
        raise SystemExit("labels do not cover exactly the encounters")
    split = pd.read_csv(args.data / "encounters.csv").set_index("genc_id").split
    problems = {}
    for name, directory in SPLIT_DIR.items():
        members = set(split[split == name].index)
        write(tables, args.out / "official" / directory, labels[labels.index.isin(members)], members)
        problems[f"official/{directory}"] = validate(args.out / "official" / directory)

    # one uniform per (encounter, group), shared by every hour and profile, so missingness is nested
    draws = pd.DataFrame(np.random.default_rng(args.seed + 1).random((len(ids), len(GROUPS))), index=ids, columns=GROUPS)
    manifest = []
    for profile in args.profiles:
        for hour in args.hours:
            view = snapshot(tables, PROFILES[profile], hour, draws)
            folder = args.out / "scenarios" / profile / f"h{hour:g}"
            write(view, folder, labels)
            problems[f"scenarios/{profile}/h{hour:g}"] = validate(folder)
            manifest.append(describe(view, profile, hour, len(ids)))
    pd.DataFrame(manifest).to_csv(args.out / "manifest.csv", index=False)

    bad = {k: v for k, v in problems.items() if v}
    print(f"wrote {len(problems)} folders under {args.out}; schema problems in {len(bad)}")
    for folder, found in bad.items():
        print(f"  {folder}: {found}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
