"""Score the Second Look models on a GEMMI-shaped synthetic cohort and report discrimination overall and by what is missing.

The cohort (genc_id, finding, lab_name, ...) is converted into the official schema the models read (encounter_num,
rhythm/st_segment/..., test_name/unit/time, ...), run through backend/model/run_models.py, and scored against the labels.

"Masked" means never recorded for that encounter: no troponin draw, no ECG row. Subsets are inclusive, so an encounter
with neither is in all three; "exclusive" rows split them apart.

Mapping the cohort cannot express is left unknown (blank), never guessed: income quintile, sodium, urea, SpO2, and the
comorbidities with no counterpart in the models' list (hypertension, hyperlipidemia, prior CAD, atrial fibrillation,
smoking). Lab results are taken as available at their collection time. A normal-sinus-rhythm finding is read as a
normal tracing; any other ECG finding sets only the field it names.

From backend/:
  .venv/bin/python scripts/eval_synthetic.py --data /path/to/cohort
"""
import argparse
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

BACKEND = Path(__file__).resolve().parent.parent
MODEL_DIR = BACKEND / "model"
MODELS = ("embedding", "embedding-narrow")
AS_OF = (0.0, 0.5, 1.0, 2.0, 3.0, 4.0, 6.0)
BASE = datetime(2025, 1, 1, tzinfo=timezone.utc)

COMORBIDITY = {"chronic_kidney_disease": "Chronic kidney disease", "copd": "Chronic pulmonary disease, including COPD",
               "heart_failure": "Congestive heart failure", "dementia": "Dementia", "diabetes": "Diabetes"}
REASON = {"chest pain -- rule out ACS": "Chest discomfort", "dyspnea": "Shortness of breath",
          "abdominal pain -- rule out GI cause": "Abdominal pain", "acute abdomen -- surgical consult": "Abdominal pain",
          "presyncope": "Lightheadedness", "bilateral leg edema -- heart failure workup": "Leg swelling"}
IMAGING = {"chest_xray": "X-ray", "ct_head": "CT", "ct_chest": "CT", "echo": "Echocardiography",
           "abdominal_ultrasound": "Ultrasound"}
LABS = {"troponin_i_ng_l": ("high-sensitivity troponin i", "ng/L"), "creatinine_umol_l": ("creatinine", "umol/L"),
        "wbc_10e9_l": ("wbc", "10^9/L"), "glucose_mmol_l": ("glucose", "mmol/L"),
        "hemoglobin_g_l": ("haemoglobin", "g/L"), "potassium_mmol_l": ("potassium", "mmol/L")}
VITALS = {"heart_rate": ("heart_rate", "bpm"), "systolic_bp": ("systolic_bp", "mmHg"),
          "diastolic_bp": ("diastolic_bp", "mmHg"), "respiratory_rate": ("respiratory_rate", "breaths/min"),
          "temperature_c": ("temperature_c", "°C")}
NORMAL_ECG = {"rhythm": "Normal sinus", "st_segment": "Normal", "t_wave": "Normal", "q_wave": "Normal",
              "affected_region": "None", "conduction_abnormality": "None"}
ECG = {"normal sinus rhythm": NORMAL_ECG, "atrial fibrillation": {"rhythm": "Atrial fibrillation"},
       "ST elevation": {"st_segment": "Elevation"}, "ST depression": {"st_segment": "Depression"},
       "T-wave inversion": {"t_wave": "Inverted"}, "non-specific ST changes": {"t_wave": "Nonspecific abnormality"},
       "left bundle branch block": {"conduction_abnormality": "LBBB"}}
ECG_COLUMNS = ["rhythm", "st_segment", "t_wave", "q_wave", "affected_region", "conduction_abnormality"]


def stamp(hours: pd.Series) -> pd.Series:
    return hours.map(lambda h: (BASE + timedelta(hours=float(h))).isoformat())


def convert(source: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    read = lambda name: pd.read_csv(source / f"{name}.csv")
    enc = read("encounters")
    pd.DataFrame({"encounter_num": enc.genc_id, "hospital_num": enc.hospital_num,
                  "presentation_time": BASE.isoformat(), "age": enc.age, "sex": enc.sex,
                  "income_quintile": np.nan}).to_csv(out / "encounters.csv", index=False)

    comorb = read("comorbidities")
    comorb = comorb[comorb.condition.isin(COMORBIDITY)]
    pd.DataFrame({"encounter_num": comorb.genc_id, "comorbidity": comorb.condition.map(COMORBIDITY)}) \
        .to_csv(out / "comorbidities.csv", index=False)

    reason = read("admission_reasons")
    pd.DataFrame({"encounter_num": reason.genc_id, "admission_reason": reason.reason.map(lambda r: REASON.get(r, r))}) \
        .to_csv(out / "admission_reasons.csv", index=False)

    complaint = read("presenting_complaints")
    pd.DataFrame({"encounter_num": complaint.genc_id, "complaint_text": complaint.complaint_text}) \
        .to_csv(out / "presenting_complaints.csv", index=False)

    ecg = read("ecg")
    fields = pd.DataFrame([ECG[f] for f in ecg.finding], columns=ECG_COLUMNS)
    pd.concat([pd.DataFrame({"encounter_num": ecg.genc_id.to_numpy(),
                             "performed_date_time": stamp(ecg.hours_from_admission).to_numpy()}), fields], axis=1) \
        .to_csv(out / "ecg.csv", index=False)

    vitals = read("vitals").melt(id_vars=["genc_id", "hours_from_admission"], value_vars=list(VITALS),
                                 var_name="column", value_name="value").dropna(subset=["value"])
    pd.DataFrame({"encounter_num": vitals.genc_id, "measurement_time": stamp(vitals.hours_from_admission),
                  "vital_type": vitals.column.map(lambda c: VITALS[c][0]), "value": vitals.value,
                  "unit": vitals.column.map(lambda c: VITALS[c][1])}).to_csv(out / "vitals.csv", index=False)

    labs = read("labs")
    when = stamp(labs.hours_from_admission)
    pd.DataFrame({"encounter_num": labs.genc_id, "test_name": labs.lab_name.map(lambda n: LABS[n][0]),
                  "value": labs.value, "unit": labs.lab_name.map(lambda n: LABS[n][1]),
                  "collection_time": when, "result_available_time": when}).to_csv(out / "labs.csv", index=False)

    imaging = read("imaging_orders")
    pd.DataFrame({"encounter_num": imaging.genc_id, "order_id": range(len(imaging)),
                  "modality": imaging.order.map(IMAGING), "order_time": stamp(imaging.hours_from_admission)}) \
        .to_csv(out / "imaging_orders.csv", index=False)


def labels_of(source: Path) -> pd.Series:
    frames = [pd.read_csv(source / name) for name in ("labels_train.csv", "labels_val.csv", "labels_test_HOLDOUT.csv")]
    return pd.concat(frames).set_index("genc_id").mi_6h


def subsets(source: Path, ids: pd.Index) -> dict[str, pd.Series]:
    trop = pd.read_csv(source / "labs.csv").query("lab_name == 'troponin_i_ng_l'").genc_id
    ecg = pd.read_csv(source / "ecg.csv").genc_id
    no_trop, no_ecg = ~ids.isin(trop), ~ids.isin(ecg)
    masks = {"all data": np.ones(len(ids), bool), "troponin masked": no_trop, "ECG masked": no_ecg,
             "both masked": no_trop & no_ecg, "troponin masked, ECG present": no_trop & ~no_ecg,
             "ECG masked, troponin present": no_ecg & ~no_trop, "neither masked": ~no_trop & ~no_ecg}
    return {name: pd.Series(mask, index=ids) for name, mask in masks.items()}


def auroc_ci(y: np.ndarray, p: np.ndarray, rng: np.random.Generator, draws: int = 300):
    scores = []
    for _ in range(draws):
        i = rng.integers(0, len(y), len(y))
        if 0 < y[i].sum() < len(i):
            scores.append(roc_auc_score(y[i], p[i]))
    return np.percentile(scores, [2.5, 97.5]) if scores else (np.nan, np.nan)


def score(y: np.ndarray, p: np.ndarray, rng) -> dict:
    row = {"n": len(y), "positives": int(y.sum()), "prevalence": y.mean()}
    if 0 < y.sum() < len(y):
        lo, hi = auroc_ci(y, p, rng)
        row.update(auroc=roc_auc_score(y, p), auroc_lo=lo, auroc_hi=hi, auprc=average_precision_score(y, p))
    row["brier"] = brier_score_loss(y, p)
    row["mean_pred"] = p.mean()
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True, help="synthetic cohort folder")
    parser.add_argument("--work", type=Path, default=BACKEND / "model" / "output" / "synthetic_eval",
                        help="where converted data, predictions and the results table go (gitignored)")
    parser.add_argument("--skip-run", action="store_true", help="reuse predictions already in --work")
    parser.add_argument("--splits", nargs="+", choices=("train", "val", "test"),
                        help="evaluate only these splits of the cohort (default: all encounters)")
    args = parser.parse_args()

    converted, predictions = args.work / "converted", args.work / "predictions"
    if not args.skip_run:
        convert(args.data, converted)
        subprocess.run([sys.executable, str(MODEL_DIR / "run_models.py"), "--data", str(converted), "--no-download",
                        "--out-dir", str(predictions), "--top", "0", "--as-of", *map(str, AS_OF),
                        "--models", *MODELS], check=True, cwd=MODEL_DIR)

    y = labels_of(args.data)
    if args.splits:
        split = pd.read_csv(args.data / "encounters.csv").set_index("genc_id").split
        y = y[y.index.isin(split[split.isin(args.splits)].index)]
    masks = subsets(args.data, y.index)
    rng = np.random.default_rng(0)
    rows = []
    for model in MODELS:
        for hours in AS_OF:
            pred = pd.read_csv(predictions / model / f"{hours:g}h.csv").set_index("encounter_num").predicted_probability
            pred = pred.reindex(y.index)
            if pred.isna().any():
                raise SystemExit(f"{model} {hours:g}h: {int(pred.isna().sum())} encounters have no prediction")
            for name, mask in masks.items():
                rows.append({"model": model, "as_of_h": hours, "subset": name,
                             **score(y[mask].to_numpy(), pred[mask].to_numpy(), rng)})
    table = pd.DataFrame(rows)
    table.to_csv(args.work / "results.csv", index=False)
    print(f"\nwrote {args.work / 'results.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
