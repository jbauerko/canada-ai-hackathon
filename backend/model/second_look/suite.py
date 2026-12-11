"""MI model suite with a continuous cutoff time: features are built as of any hour from 0 to 6, models train on
snapshots at random cutoffs, calibration varies smoothly with time, and drivers come from grouped TreeSHAP.

Every model is a column selection (plus flags) over one shared feature registry, so the models differ
only in the optimization under test. Stages: arrival, initial-vitals, 1h, 6h.
"""

import hashlib
import json
import os
import re
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb

import concepts as C
import pipeline as p
from numerical import fit_intercept, fit_platt

WINDOW_H = 6.  # the information window; later cutoffs behave as 6 hours
AS_OF_HOURS = (0., .5, 1., 2., 3., 4., 6.)  # default reporting grid and calibration grid


def label(hours):
    return f"{hours:g}h"


STAGES = {label(h): h for h in AS_OF_HOURS}  # reporting labels -> cutoff hours
VITALS = ("hr", "sbp", "dbp", "respiratory_rate", "temperature")
VITAL_ALIAS = {"heart_rate": "hr", "pulse": "hr", "systolic_bp": "sbp", "diastolic_bp": "dbp",
               "rr": "respiratory_rate", "temp": "temperature", "temperature_c": "temperature"}
ECG_COLUMNS = ("rhythm", "st_segment", "t_wave", "q_wave", "affected_region", "conduction_abnormality")
LAB_STATS = ("first", "last", "min", "max", "mean", "std", "count", "delta", "first_minute", "last_minute")
SERIAL_STATS = ("latest", "delta", "slope", "range", "median", "std")
SYMPTOMS = (*C.SYMPTOM_LEX, *C.RADIATION_LEX)
ATTRIBUTES = ("onset_h", "sudden", "exertional", "persistent", "pleuritic", "severity")
STATE_VALUE = {"present": 1., "denied": 0., "history": .5, "uncertain": .5, "conflict": .5}
TEXT_SOURCES = ("complaint", "comorb", "reason", "ecg")
DROP_PROBS = {"complaint": .10, "comorb": .20, "reason": .10, "ecg": .30, "vit": .10, "lab": .30, "imaging": .10}
XGB_PARAMS = {"objective": "binary:logistic", "tree_method": "hist", "max_depth": 3, "eta": .04, "subsample": .85,
              "colsample_bytree": .85, "lambda": 5., "seed": 42}
ROUNDS = 300
TUNED_XGB = {"max_depth": 3, "eta": .02, "min_child_weight": 5, "subsample": .8, "colsample_bytree": .7,
             "lambda": 5., "gamma": .5}  # a teammate's tuned XGBoost settings
TUNED_ROUNDS = 900
MONOTONE_STATS = ("first", "last", "min", "max", "mean", "delta")  # troponin summaries that can only raise risk
MAX_SLOPE = 10.  # a fitted Platt slope above this is a near-constant score being stretched, not a correction

# name -> options. mask: train on random-cutoff snapshots and group-dropout copies. extras: optional column families.
SPECS = {
    "base": {"mask": True},
    "base-no-masking": {"mask": False},
    "clinical-only": {"mask": True, "drop_groups": {"imaging"}, "drop_workflow": True},
    "restricted": {"mask": True, "restricted": True},
    "bge-embeddings": {"mask": True, "extras": {"bge"}},
    "bge-embeddings-tuned": {"mask": True, "extras": {"bge"}, "tuned": True},
    "bge-embeddings-monotone": {"mask": True, "extras": {"bge"}, "monotone": True},
    "bge-embeddings-tuned-monotone": {"mask": True, "extras": {"bge"}, "tuned": True, "monotone": True},
    "bge-embeddings-narrow": {"mask": True, "extras": {"bge"}, "exclude": {"ecg", "troponin"}},  # chest pain stays in
    "serial-vitals": {"mask": True, "extras": {"ser"}},
    "physiology": {"mask": True, "extras": {"phys"}},
    # A teammate's model (friend.py): troponin dynamics, text flags, tuned XGBoost blended with logistic regression.
    # "friend" returns the teammate's blend unchanged; "friend-calibrated" adds the suite's time-varying calibration.
    "friend": {"kind": "friend", "calibrate": False},
    "friend-calibrated": {"kind": "friend", "calibrate": True},
    # The teammate's features and blend, trained the suite's way: one model, random-cutoff snapshots, group dropout.
    "friend-time": {"kind": "friend", "calibrate": True, "time": True},
}

LAB_RULES = {
    "high-sensitivity troponin i": {"ng/l": (1., 0.), "pg/ml": (1., 0.), "ng/ml": (1000., 0.)},
    "creatinine": {"umol/l": (1., 0.), "mg/dl": (88.4, 0.)},
    "glucose": {"mmol/l": (1., 0.), "mg/dl": (1 / 18.0182, 0.)},
    "haemoglobin": {"g/l": (1., 0.), "g/dl": (10., 0.)},
    "potassium": {"mmol/l": (1., 0.), "meq/l": (1., 0.)},
    "sodium": {"mmol/l": (1., 0.), "meq/l": (1., 0.)},
    "urea": {"mmol/l": (1., 0.), "mg/dl": (1 / 6.006, 0.)},
    "wbc": {"10^9/l": (1., 0.), "10^3/ul": (1., 0.), "k/ul": (1., 0.)},
}
VITAL_RULES = {
    "sbp": {"mmhg": (1., 0.), "kpa": (7.50062, 0.)}, "dbp": {"mmhg": (1., 0.), "kpa": (7.50062, 0.)},
    "hr": {"bpm": (1., 0.), "beats/min": (1., 0.)},
    "respiratory_rate": {"breaths/min": (1., 0.), "/min": (1., 0.), "rpm": (1., 0.)},
    "temperature": {"°c": (1., 0.), "c": (1., 0.), "°f": (5 / 9, -32 * 5 / 9), "f": (5 / 9, -32 * 5 / 9)},
}
FILES = {"enc": ("encounters",), "comorb": ("comorbidities", "comorbities", "comorbidity"),
         "reason": ("admission_reasons", "admission_reason"),
         "complaint": ("presenting_complaint", "presenting_complaints", "preseting_complaint"),
         "ecg": ("ecg",), "vitals": ("vitals",), "labs": ("labs",), "imaging": ("imaging", "imaging_orders"),
         "labels": ("labels",)}
COLUMN_FIX = {"comorbities": "comorbidity", "comorbidities": "comorbidity",
              "conductoion_abnormality": "conduction_abnormality", "performed_datetime": "performed_date_time"}


# ---------------------------------------------------------------- column registry ---
def group_of(name):
    head, _, rest = name.partition("__")
    if head == "bge":
        return rest
    return {"sym": "complaint", "att": "complaint", "text": "complaint", "comorb": "comorb", "reason": "reason",
            "ecg": "ecg", "lab": "lab", "vit": "vit", "ser": "vit", "phys": "vit",
            "imaging": "imaging"}.get(head, "demo")


def is_workflow(name):
    """Counts and timings describe ordering behaviour rather than the patient."""
    return name.endswith(("__count", "__first_minute", "__last_minute", "__minutes"))


ALL_EXCLUSIONS = {"chest", "ecg", "troponin"}
ECG_WORDS = re.compile(r"\becg\b|\bekg\b|electrocardio|st[- ]?(?:segment )?(?:elevation|depression)|t[- ]?wave|q[- ]?wave|"
                       r"bundle branch|\bstemi\b", re.I)
TROPONIN_WORDS = re.compile(r"troponin|\btrop\b|\bhs-?tn", re.I)


def exclusions(spec):
    """Evidence a model is blind to: chest pain, the ECG, troponin. `restricted` means all three."""
    return set(ALL_EXCLUSIONS) if spec.get("restricted") else set(spec.get("exclude", ()))


def excluded(name, exclude):
    if "ecg" in exclude and group_of(name) == "ecg":
        return True
    if "troponin" in exclude and "troponin" in name:
        return True
    return "chest" in exclude and (name.startswith(("sym__chest_pain", "sym__rad_", "sym__hx_chest_pain", "att__"))
                                   or ("reason__" in name and "chest" in name.lower()))


def excluded_when_restricted(name):
    return excluded(name, ALL_EXCLUSIONS)


def scrub(text, exclude):
    """Remove sentences that mention an excluded test, so free text cannot carry it back in."""
    patterns = [rx for key, rx in (("ecg", ECG_WORDS), ("troponin", TROPONIN_WORDS)) if key in exclude]
    if not patterns or not text:
        return text
    return " ".join(s.strip() for s in re.split(r"(?<=[.;\n])", text) if s.strip()
                    and not any(rx.search(s) for rx in patterns))


def select(names, spec):
    keep = []
    for name in names:
        tag = name.partition("__")[0]
        if tag in ("bge", "ser", "phys") and tag not in spec.get("extras", ()):
            continue
        if group_of(name) in spec.get("drop_groups", ()) or (spec.get("drop_workflow") and is_workflow(name)):
            continue
        if excluded(name, exclusions(spec)):
            continue
        keep.append(name)
    return keep


DRIVER_LABEL = {"demo": "Demographics", "complaint": "Presenting complaint", "comorb": "Medical history",
                "reason": "Admission reason", "ecg": "ECG", "vit": "Vitals", "lab": "Laboratory results",
                "imaging": "Imaging orders"}


def driver_group(name):
    return "Troponin" if "troponin" in name else DRIVER_LABEL[group_of(name)]


# ------------------------------------------------------------------------ loading ---
def read_table(directory, key):
    for stem in FILES[key]:
        path = Path(directory) / f"{stem}.csv"
        if path.exists():
            frame = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""], low_memory=False)
            frame.columns = [COLUMN_FIX.get(c.strip(), c.strip()) for c in frame.columns]
            if "encounter_num" in frame:
                frame["encounter_num"] = frame["encounter_num"].str.strip()
            return frame
    raise FileNotFoundError(f"{directory}: none of {[s + '.csv' for s in FILES[key]]} found")


def unit_key(unit):
    return str(unit).strip().lower().replace("µ", "u").replace("μ", "u").replace(" ", "")


def normalise(frame, rules, aliases=None):
    """Convert to canonical units. A measurement/unit pair without a rule becomes missing, with a warning."""
    key = frame["measure_raw"].astype(str).str.strip().str.lower()
    if aliases:
        key = key.map(lambda k: aliases.get(k, k))
    unit = frame["unit"].map(unit_key)
    value = pd.to_numeric(frame["value"], errors="coerce").to_numpy(float).copy()
    good = np.zeros(len(frame), bool)
    for k, u in pd.DataFrame({"k": key, "u": unit}).drop_duplicates().itertuples(index=False):
        rule = rules.get(k, {}).get(u)
        rows = ((key == k) & (unit == u)).to_numpy()
        if rule is None:
            print(f"Warning: no unit rule for {k!r} in {u!r}; {int(rows.sum())} values treated as missing")
            continue
        value[rows] = value[rows] * rule[0] + rule[1]
        good |= rows
    value[~good] = np.nan
    return frame.assign(measure=key, value=value)


def hours(times, presentation):
    return (pd.to_datetime(times, errors="coerce", utc=True) - presentation).dt.total_seconds() / 3600.


def load(directory, part=(0., 1.), labels=False):
    """Read a partition (optionally a hashed segment of it) into time-aligned tables. Pass a list of
    (directory, segment) pairs instead to pool several sources, for example train plus validation."""
    sources = directory if isinstance(directory, list) else [(directory, part)]
    encs, tables, lab = [], {k: [] for k in ("comorb", "reason", "complaint", "ecg", "vitals", "labs", "imaging")}, {}
    for source, segment in sources:
        source = Path(source)
        enc = read_table(source, "enc")
        if enc["encounter_num"].isna().any() or enc["encounter_num"].duplicated().any():
            raise ValueError(f"{source}: empty or duplicate encounter_num")
        all_ids = sorted(enc["encounter_num"])
        ids = [k for k in all_ids if p.in_part(k, segment)]
        if not ids:
            raise ValueError(f"Segment {segment} of {source} contains no encounters")
        keep = set(ids)
        encs.append(enc[enc["encounter_num"].isin(keep)].set_index("encounter_num").loc[ids])
        for key in tables:
            table = read_table(source, key)
            tables[key].append(table[table["encounter_num"].isin(keep)])
        if labels:
            if not (source / "labels.csv").exists():
                raise FileNotFoundError(f"{source}: labels.csv missing")
            table = read_table(source, "labels")
            found = dict(zip(table["encounter_num"], table["label"].astype(float).astype(int)))
            if set(found) != set(all_ids) or not set(found.values()) <= {0, 1}:
                raise ValueError(f"{source} needs exactly one binary label per encounter")
            lab.update({k: found[k] for k in ids})
    enc = pd.concat(encs)
    if enc.index.duplicated().any():
        raise ValueError("Pooled sources share encounter IDs")
    ids = sorted(enc.index)
    enc = enc.loc[ids]
    presentation = pd.to_datetime(enc["presentation_time"], errors="coerce", utc=True)
    d = {"ids": ids, "enc": enc}
    for key, parts in tables.items():
        d[key] = pd.concat(parts).reset_index(drop=True)
    pres = lambda f: f["encounter_num"].map(presentation)
    d["ecg"]["t"] = hours(d["ecg"]["performed_date_time"], pres(d["ecg"]))
    d["imaging"]["t"] = hours(d["imaging"]["order_time"], pres(d["imaging"]))
    d["vitals"] = normalise(d["vitals"].assign(measure_raw=d["vitals"]["vital_type"]), VITAL_RULES, VITAL_ALIAS)
    d["vitals"]["t"] = hours(d["vitals"]["measurement_time"], pres(d["vitals"]))
    d["labs"] = normalise(d["labs"].assign(measure_raw=d["labs"]["test_name"]), LAB_RULES)
    d["labs"]["t_collect"] = hours(d["labs"]["collection_time"], pres(d["labs"]))
    d["labs"]["t_result"] = hours(d["labs"]["result_available_time"], pres(d["labs"]))
    parse_complaints(d)
    first = d["ecg"][(d["ecg"]["t"] >= 0) & (d["ecg"]["t"] <= 6)].sort_values("t").drop_duplicates("encounter_num")
    first = first.set_index("encounter_num")
    d["ecg_first_t"] = first["t"].reindex(ids)
    text = {k: "; ".join(f"{c}: {row[c]}" for c in ECG_COLUMNS if pd.notna(row[c]))
            for k, row in first[list(ECG_COLUMNS)].iterrows()}
    d["ecg_first_text"] = pd.Series([text.get(k, "") for k in ids], index=ids)
    d["y"] = np.asarray([lab[k] for k in ids]) if labels else None
    if labels and set(d["y"]) != {0, 1}:
        raise ValueError(f"{sources} needs both classes present")
    return d


def parse_complaints(d):
    ids = d["ids"]
    text = d["complaint"].drop_duplicates("encounter_num").set_index("encounter_num")["complaint_text"] \
        .reindex(ids)
    columns = {f"sym__{c}": np.full(len(ids), np.nan) for c in SYMPTOMS}
    columns.update({f"att__{a}": np.full(len(ids), np.nan) for a in ATTRIBUTES})
    columns["sym__hx_chest_pain"] = np.full(len(ids), np.nan)
    retained = []
    for i, raw in enumerate(text):
        if not isinstance(raw, str) or not raw.strip():
            retained.append("")
            continue
        parsed = C.parse_complaint(raw)
        for key, state in parsed["sym"].items():
            columns[f"sym__{key}"][i] = STATE_VALUE[state]
        for key in ATTRIBUTES:
            if parsed["attrs"].get(key) is not None:
                columns[f"att__{key}"][i] = parsed["attrs"][key]
        columns["sym__hx_chest_pain"][i] = float("chest_pain" in parsed["hx"])
        excluded = {"chest_pain", *C.RADIATION_LEX}
        keep = {k: s for k, s in parsed["sym"].items() if k not in excluded}
        pieces = [f"{k.replace('_', ' ')}: {keep[k]}" for k in sorted(keep)]
        pieces += [f"{k.replace('_', ' ')}: historical" for k in sorted(parsed["hx"] - excluded) if keep.get(k) != "history"]
        retained.append("; ".join(pieces))
    d["sym"] = columns
    d["complaint_text"] = pd.Series([t if isinstance(t, str) else "" for t in text], index=ids)
    d["restricted_text"] = pd.Series(retained, index=ids)


def make_vocab(d):
    return {"comorb": sorted(d["comorb"]["comorbidity"].dropna().unique()),
            "reason": sorted(d["reason"]["admission_reason"].dropna().unique()),
            "imaging": sorted(d["imaging"]["modality"].dropna().unique()),
            "labs": sorted(d["labs"]["measure"].dropna().unique()),
            "ecg": {c: sorted(d["ecg"][c].dropna().unique()) for c in ECG_COLUMNS}}


# ---------------------------------------------------------------- stage features ---
def multihot(frame, column, vocabulary, prefix, ids):
    out = {f"{prefix}__{v}": np.zeros(len(ids)) for v in vocabulary}
    position = {k: i for i, k in enumerate(ids)}
    for key, value in frame[["encounter_num", column]].dropna().itertuples(index=False):
        if f"{prefix}__{value}" in out:
            out[f"{prefix}__{value}"][position[key]] = 1.
    return out


def trajectories(V, ids):
    out = {f"ser__{m}__{s}": np.full(len(ids), np.nan) for m in VITALS for s in SERIAL_STATS}
    if V.empty:
        return out
    position = {k: i for i, k in enumerate(ids)}
    V = V.sort_values(["encounter_num", "measure", "t"])
    enc, measure = V["encounter_num"].to_numpy(), V["measure"].to_numpy()
    t, v = V["t"].to_numpy(float), V["value"].to_numpy(float)
    edges = np.flatnonzero((enc[1:] != enc[:-1]) | (measure[1:] != measure[:-1])) + 1
    for lo, hi in zip(np.r_[0, edges], np.r_[edges, len(V)]):
        times, inverse = np.unique(t[lo:hi], return_inverse=True)
        if len(times) < 2:
            continue
        readings = np.bincount(inverse, weights=v[lo:hi]) / np.bincount(inverse)  # ties averaged
        centred = times - times.mean()
        row = position[enc[lo]]
        stats = (readings[-1], readings[-1] - readings[0], centred @ readings / (centred @ centred),
                 np.ptp(readings), np.median(readings), np.std(readings))
        for stat, value in zip(SERIAL_STATS, stats):
            out[f"ser__{measure[lo]}__{stat}"][row] = value
    return out


def frame(d, vocab, cutoff):
    """Every candidate column as of a cutoff time (hours after presentation). The cutoff is a number, or one
    value per encounter. Evidence that has not happened yet is NaN, never 0."""
    ids = d["ids"]
    n = len(ids)
    cut = np.clip(np.broadcast_to(np.asarray(cutoff, float), (n,)), 0., WINDOW_H)
    limit = pd.Series(cut, index=ids)
    upto = lambda table, column: (table[column] >= 0) & (table[column] <= table["encounter_num"].map(limit))
    nan = lambda: np.full(n, np.nan)
    enc = d["enc"]
    sex = enc["sex"].astype(str).str.upper().str[0]
    cols = {"age": pd.to_numeric(enc["age"], errors="coerce").to_numpy(float),
            "sex_male": np.where(enc["sex"].isna(), np.nan, (sex == "M").astype(float)),
            "hospital_num": pd.to_numeric(enc["hospital_num"], errors="coerce").to_numpy(float),
            "income_quintile": pd.to_numeric(enc["income_quintile"], errors="coerce").to_numpy(float)}
    cols["asof__hours"] = cut
    cols.update(d["sym"])
    cols.update(multihot(d["comorb"], "comorbidity", vocab["comorb"], "comorb", ids))
    cols.update(multihot(d["reason"], "admission_reason", vocab["reason"], "reason", ids))
    # ECG: latest tracing in the window, one-hot over the training vocabulary
    ecg_cols = {f"ecg__{c}={v}": nan() for c in ECG_COLUMNS for v in vocab["ecg"][c]}
    ecg_cols["ecg__minutes"] = nan()
    e = d["ecg"][upto(d["ecg"], "t")]
    latest = e.sort_values("t").drop_duplicates("encounter_num", keep="last").set_index("encounter_num")
    for c in ECG_COLUMNS:
        s = latest[c].reindex(ids)
        for v in vocab["ecg"][c]:
            ecg_cols[f"ecg__{c}={v}"] = np.where(s.isna(), np.nan, (s == v).astype(float))
    ecg_cols["ecg__minutes"] = (latest["t"] * 60).reindex(ids).to_numpy(float)
    cols.update(ecg_cols)
    # Labs: collected and resulted inside the window
    lab_cols = {f"lab__{m}__{s}": nan() for m in vocab["labs"] for s in LAB_STATS}
    L = d["labs"]
    L = L[L["value"].notna() & upto(L, "t_collect") & upto(L, "t_result")]
    L = L.assign(minute=L["t_result"] * 60).sort_values(["encounter_num", "t_result"])
    if len(L):
        agg = L.groupby(["encounter_num", "measure"]).agg(
            first=("value", "first"), last=("value", "last"), min=("value", "min"), max=("value", "max"),
            mean=("value", "mean"), std=("value", "std"), count=("value", "count"),
            first_minute=("minute", "first"), last_minute=("minute", "last"))
        agg["delta"] = agg["last"] - agg["first"]
        for (measure, stat) in ((m, s) for m in vocab["labs"] for s in LAB_STATS):
            if measure in agg.index.get_level_values("measure"):
                lab_cols[f"lab__{measure}__{stat}"] = agg.xs(measure, level="measure")[stat] \
                    .reindex(ids).to_numpy(float)
    cols.update(lab_cols)
    # Vitals: first measurement per type, plus the serial and physiology families
    vit_cols = {f"vit__{m}__{s}": nan() for m in VITALS for s in ("first", "first_minute")}
    ser_cols = {f"ser__{m}__{s}": nan() for m in VITALS for s in SERIAL_STATS}
    phys_cols = {f"phys__{k}": nan() for k in ("shock_index", "pulse_pressure", "mean_arterial_pressure")}
    V = d["vitals"]
    V = V.loc[V["value"].notna() & V["measure"].isin(VITALS) & upto(V, "t"),
              ["encounter_num", "measure", "t", "value"]]
    first = V.sort_values(["encounter_num", "t"]).groupby(["encounter_num", "measure"]).first()
    for m in VITALS:
        if m in first.index.get_level_values("measure"):
            row = first.xs(m, level="measure")
            vit_cols[f"vit__{m}__first"] = row["value"].reindex(ids).to_numpy(float)
            vit_cols[f"vit__{m}__first_minute"] = (row["t"] * 60).reindex(ids).to_numpy(float)
    hr, sbp, dbp = (vit_cols[f"vit__{m}__first"] for m in ("hr", "sbp", "dbp"))
    with np.errstate(divide="ignore", invalid="ignore"):
        phys_cols["phys__shock_index"] = np.where(sbp > 0, hr / sbp, np.nan)
    phys_cols["phys__pulse_pressure"] = sbp - dbp
    phys_cols["phys__mean_arterial_pressure"] = dbp + (sbp - dbp) / 3.
    ser_cols = trajectories(V, ids)  # needs two distinct times, so it fills in as measurements accrue
    cols.update(vit_cols), cols.update(ser_cols), cols.update(phys_cols)
    # Imaging orders by modality
    img = {f"imaging__{m}__count": nan() for m in vocab["imaging"]}
    I = d["imaging"]
    I = I[upto(I, "t")].dropna(subset=["modality"])
    for m in vocab["imaging"]:
        counts = I[I["modality"] == m].groupby("encounter_num").size()
        img[f"imaging__{m}__count"] = counts.reindex(ids).fillna(0).to_numpy(float)
    cols.update(img)
    return pd.DataFrame(cols, index=ids)


# --------------------------------------------------------------------- text scores ---
def documents(d, exclude):
    """Free-text sources per encounter: the text each score channel reads."""
    ids = d["ids"]
    complaint = d["restricted_text"] if "chest" in exclude else d["complaint_text"].map(lambda x: scrub(x, exclude))
    keep = (lambda texts: tuple(x for x in texts if "chest" not in x.lower())) if "chest" in exclude else tuple
    return {
        "complaint": [(t,) if t else () for t in complaint],
        "comorb": [tuple(sorted(set(g))) for g in
                   d["comorb"].dropna(subset=["comorbidity"]).groupby("encounter_num")["comorbidity"]
                   .agg(list).reindex(ids).map(lambda x: x if isinstance(x, list) else [])],
        "reason": [keep(sorted(set(g))) for g in
                   d["reason"].dropna(subset=["admission_reason"]).groupby("encounter_num")["admission_reason"]
                   .agg(list).reindex(ids).map(lambda x: x if isinstance(x, list) else [])],
        "ecg": [() if "ecg" in exclude else ((t,) if t else ()) for t in d["ecg_first_text"]],
    }


def embed_texts(texts, bge_dir, threads, cache_dir=None):
    """Encoder vectors for texts. With a cache folder, texts encoded by any earlier run (any model, train or score)
    are read back from disk and only the new ones are encoded. The cache is keyed by the exact text and by the
    encoder files and device, so a different checkpoint, or GPU instead of CPU, never reuses stale vectors."""
    texts = sorted(set(texts))
    if cache_dir is None:
        return p.embed([(tuple(texts),)], Path(bge_dir), threads) if texts else {}
    fingerprint = p.fingerprints(bge_dir)
    device = "gpu" if os.environ.get("SECOND_LOOK_GPU") == "1" else "cpu"
    tag = hashlib.sha256((fingerprint["model.onnx"] + fingerprint["tokenizer.json"] + device).encode()).hexdigest()[:16]
    path = Path(cache_dir) / f"embeddings_{tag}.npz"
    key = lambda text: hashlib.sha1(text.encode("utf-8")).hexdigest()
    stored = {}
    if path.exists():
        with np.load(path, allow_pickle=False) as archive:
            stored = dict(zip(archive["keys"].tolist(), archive["vectors"]))
    missing = [text for text in texts if key(text) not in stored]
    print(f"Embeddings: {len(texts) - len(missing)} cached, {len(missing)} to encode ({device})", flush=True)
    if missing:
        fresh = p.embed([(tuple(missing),)], Path(bge_dir), threads)
        for text in missing:
            stored[key(text)] = np.asarray(fresh[text], dtype=np.float32)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp.npz")
        np.savez(temporary, keys=np.asarray(list(stored)), vectors=np.stack(list(stored.values())))
        os.replace(temporary, path)
    return {text: stored[key(text)] for text in texts}


def dense_matrix(docs, vectors):
    rows = [np.mean([vectors[t] for t in doc], axis=0) if doc else np.full(p.BGE_DIM, np.nan, np.float32)
            for doc in docs]
    return p.unit(np.asarray(rows))


def channels(spec):
    names = [("text__sparse_word", "complaint", "word"), ("text__sparse_char", "complaint", "char")]
    if "bge" in spec.get("extras", ()):
        names += [(f"bge__{s}", s, "dense") for s in TEXT_SOURCES if not (s == "ecg" and "ecg" in exclusions(spec))]
    return names


def estimator(kind):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    if kind == "dense":
        return LogisticRegression(max_iter=1000)
    options = {"analyzer": "word", "ngram_range": (1, 2)} if kind == "word" else {
        "analyzer": "char_wb", "ngram_range": (3, 5)}
    return make_pipeline(TfidfVectorizer(**options, min_df=2, sublinear_tf=True, max_features=25000),
                         LogisticRegression(max_iter=1000))


def channel_inputs(docs, kind, vectors):
    if kind == "dense":
        values = dense_matrix(docs, vectors)
        return values, np.isfinite(values[:, 0])
    values = np.asarray([" ".join(doc) for doc in docs])
    return values, np.asarray([bool(v) for v in values])


def collect_texts(docs_by_source, spec):
    wanted = [s for _, s, kind in channels(spec) if kind == "dense"]
    return sorted({t for s in wanted for doc in docs_by_source[s] for t in doc})


def fit_text(d, spec, vectors):
    """Out-of-fold scores for the fit rows plus the estimators that score every other row."""
    from sklearn.model_selection import StratifiedKFold

    docs = documents(d, exclusions(spec))
    y = d["y"]
    fitted, oof = {}, {}
    for name, source, kind in channels(spec):
        values, present = channel_inputs(docs[source], kind, vectors)
        rows = np.flatnonzero(present)
        score = np.full(len(y), np.nan)
        model = None
        if len(rows) and np.bincount(y[rows], minlength=2).min() >= 5:
            for a, b in StratifiedKFold(5, shuffle=True, random_state=42).split(rows, y[rows]):
                score[rows[b]] = estimator(kind).fit(values[rows[a]], y[rows[a]]).decision_function(values[rows[b]])
            model = estimator(kind).fit(values[rows], y[rows])
        else:
            print(f"{name}: fewer than five documented examples in a class, channel stays missing")
        fitted[name], oof[name] = model, score
    return fitted, oof


def score_text(d, spec, fitted, vectors):
    docs = documents(d, exclusions(spec))
    out = {}
    for name, source, kind in channels(spec):
        values, present = channel_inputs(docs[source], kind, vectors)
        score = np.full(len(d["ids"]), np.nan)
        if fitted[name] is not None and present.any():
            score[present] = fitted[name].decision_function(values[present])
        out[name] = score
    return out


def with_text(table, d, scores, cutoff):
    """Attach text scores; the ECG channel only exists once the first ECG has happened by the cutoff."""
    table = table.copy()
    for name, score in scores.items():
        score = np.asarray(score, float).copy()
        if name == "bge__ecg":
            seen = d["ecg_first_t"].to_numpy(float) <= np.broadcast_to(np.asarray(cutoff, float), score.shape)
            score[~seen] = np.nan
        table[name] = score
    return table


# ---------------------------------------------------------------- training copies ---
def snapshot_cutoffs(rng, n):
    """Random cutoffs over the window, skewed early because early assessments have the least information."""
    return WINDOW_H * rng.random(n) ** 1.5


def masked_training_matrix(build, names, mask, y):
    """Original rows at the full window, plus three copies: a random-cutoff snapshot, a random-cutoff snapshot with
    group dropout, and the full window with group dropout. build(cutoff) returns the model matrix as of a cutoff."""
    full = build(WINDOW_H)
    if not mask:
        return full, np.asarray(y), np.ones(len(y))
    rng = np.random.default_rng(42)
    n = len(y)
    groups = {}
    for i, name in enumerate(names):
        groups.setdefault(group_of(name), []).append(i)

    def dropout(matrix):
        for group, probability in DROP_PROBS.items():
            if group in groups:
                matrix[np.ix_(rng.random(n) < probability, groups[group])] = np.nan
        return matrix

    snapshot = build(snapshot_cutoffs(rng, n))
    X = np.concatenate([full, snapshot, dropout(build(snapshot_cutoffs(rng, n))), dropout(full.copy())])
    return X, np.tile(y, 4), np.repeat([.5, 1 / 6, 1 / 6, 1 / 6], n)


def fit_time_calibration(raw_at, y, hours=AS_OF_HOURS):
    """One Platt fit per grid hour from raw probabilities; calibration_at interpolates between them."""
    fits = []
    for h in hours:
        raw = raw_at(float(h))
        fit = fit_platt(raw, y)
        clipped = np.clip(raw, 1e-6, 1 - 1e-6)
        flat = np.ptp(np.log(clipped / (1 - clipped))) < 1e-3
        if fit["b"] <= 0 or flat:  # a flat or negative slope flips or flattens rankings
            print(f"Warning: {label(h)} scores carry no usable signal (slope {fit['b']:.3g}); "
                  "using an intercept-only calibrator")
            fit = fit_intercept(raw, y)
        elif fit["b"] > MAX_SLOPE:
            # The raw scores barely vary, so the fit stretches them until probabilities saturate at 0 and 1, which
            # creates ties and ruins log loss. Keep the ordering and the signal, but cap the stretch.
            print(f"Warning: {label(h)} fitted slope {fit['b']:.3g} is capped at {MAX_SLOPE:g}")
            z = np.log(clipped / (1 - clipped))
            level = fit_intercept(1 / (1 + np.exp(-MAX_SLOPE * z)), y)
            fit = {"kind": "platt", "a": level["a"], "b": MAX_SLOPE}
        fits.append(fit)
    return {"hours": [float(h) for h in hours], "a": [f["a"] for f in fits], "b": [f["b"] for f in fits]}


def calibrate(booster, build, y, hours=AS_OF_HOURS):
    return fit_time_calibration(lambda h: booster.inplace_predict(build(h)), y, hours)


def calibration_at(calibration, cutoff):
    """Platt intercept and slope for each cutoff, linear in time between grid points, flat outside the grid."""
    return (np.interp(cutoff, calibration["hours"], calibration["a"]),
            np.interp(cutoff, calibration["hours"], calibration["b"]))


def as_parts(parts):
    """Accept one (low, high) segment or a list of them."""
    return [tuple(parts)] if not isinstance(parts[0], (tuple, list)) else [tuple(x) for x in parts]


def part_key(part):
    return f"{part[0]:g}:{part[1]:g}"


def booster_settings(spec, names, threads):
    params, rounds = {**XGB_PARAMS, "nthread": threads}, ROUNDS
    if spec.get("tuned"):
        params.update(TUNED_XGB)
        rounds = TUNED_ROUNDS
    if spec.get("monotone"):
        params["monotone_constraints"] = "(" + ",".join(
            "1" if "troponin" in n and n.rsplit("__", 1)[-1] in MONOTONE_STATS else "0" for n in names) + ")"
    return params, rounds


def train_model(model, train_dir, train_part, val_dir, val_part, out, bge_dir=None, threads=3, cal_hours=AS_OF_HOURS,
                full_from=None, embed_cache=None):
    """Fit one model on the train segment and fit calibrators on each validation segment in val_part.
    With full_from (the artifact of a finished train-only model), refit on train plus all of validation instead,
    reusing that artifact's calibrators. Such a model has seen validation, so it is only for held-out scoring."""
    spec = SPECS[model]
    if spec.get("kind") == "friend":
        import friend

        return friend.train(model, train_dir, train_part, val_dir, val_part, out, threads, cal_hours, full_from)
    if Path(out).exists():
        raise FileExistsError(f"Choose a new artifact directory: {out}")
    val_parts = as_parts(val_part)
    cals = [load(val_dir, part, labels=True) for part in val_parts]
    if full_from:
        fit = load([(train_dir, train_part), (val_dir, (0., 1.))], labels=True)
        source = json.loads((Path(full_from) / "manifest.json").read_text())
        if source["model"] != model:
            raise ValueError(f"{full_from} holds {source['model']}, not {model}")
    else:
        fit = load(train_dir, train_part, labels=True)
        if any(set(fit["ids"]) & set(c["ids"]) for c in cals):
            raise ValueError("Fit and calibration encounter IDs overlap")
    vocab = make_vocab(fit)
    vectors, encoder = {}, None
    if "bge" in spec.get("extras", ()):
        if bge_dir is None:
            raise ValueError("Supply --bge-dir containing local model.onnx and tokenizer.json")
        encoder = p.fingerprints(bge_dir)
        exclude = exclusions(spec)
        texts = sorted(set().union(*(collect_texts(documents(x, exclude), spec) for x in [fit, *cals])))
        print(f"Encoding {len(texts)} free-text strings locally", flush=True)
        vectors = embed_texts(texts, bge_dir, threads, embed_cache)
    fitted, oof = fit_text(fit, spec, vectors)
    names = select(list(with_text(frame(fit, vocab, WINDOW_H), fit, oof, WINDOW_H).columns), spec)
    as_of = lambda data, scores: (lambda cutoff: with_text(frame(data, vocab, cutoff), data, scores, cutoff)[names]
                                  .to_numpy(np.float32))
    X, y, weight = masked_training_matrix(as_of(fit, oof), names, spec["mask"], fit["y"])
    params, rounds = booster_settings(spec, names, threads)
    booster = xgb.train(params, xgb.DMatrix(X, label=y, weight=weight, nthread=threads), num_boost_round=rounds)
    if full_from:
        calibration, by_part = source["calibration"], source["calibration_by_part"]
    else:
        builds = [as_of(c, score_text(c, spec, fitted, vectors)) for c in cals]
        by_part = {part_key(part): calibrate(booster, build, c["y"], cal_hours)
                   for part, build, c in zip(val_parts, builds, cals)}
        calibration = (next(iter(by_part.values())) if len(cals) == 1 else fit_time_calibration(
            lambda h: np.concatenate([booster.inplace_predict(b(h)) for b in builds]),
            np.concatenate([c["y"] for c in cals]), cal_hours))
    manifest = {"schema_version": 4, "model": model, "spec": {k: sorted(v) if isinstance(v, set) else v
                                                              for k, v in spec.items()},
                "features": names, "vocab": vocab, "calibration": calibration, "calibration_by_part": by_part,
                "full_train": bool(full_from), "monotone_constraints": params.get("monotone_constraints"),
                "encoder_sha256": encoder, "xgboost_version": xgb.__version__,
                "n_train": len(fit["ids"]), "n_calibration": sum(len(c["ids"]) for c in cals),
                "training_rows": int(len(y)),
                "segments": {"train": [str(train_dir), *train_part],
                             "calibration": [[str(val_dir), *part] for part in val_parts], "salt": p.SEGMENT_SALT}}
    out = Path(out)
    out.mkdir(parents=True)
    booster.save_model(out / "booster.json")
    import joblib
    import sklearn

    joblib.dump(fitted, out / "text_models.joblib", compress=3)
    manifest["sklearn_version"] = sklearn.__version__
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Saved {model} ({len(names)} inputs, {len(y)} training rows{', full train' if full_from else ''}) to {out}")
    return manifest


# ------------------------------------------------------------------- prediction ---
def calibrated(margin, a, b):
    """Calibrator applied to the raw log-odds (exactly sigmoid(a + b * margin)); a and b may vary by row."""
    return 1 / (1 + np.exp(-np.clip(a + b * margin, -30, 30)))


def explain(booster, X, a, b, names, threads):
    """Grouped TreeSHAP in calibrated log-odds, converted to additive probability changes."""
    contributions = booster.predict(xgb.DMatrix(X, nthread=threads), pred_contribs=True).astype(np.float64)
    margin = booster.predict(xgb.DMatrix(X, nthread=threads), output_margin=True).astype(np.float64)
    if not np.allclose(contributions.sum(axis=1), margin, rtol=0, atol=2e-5):
        raise ValueError("TreeSHAP contributions fail raw-margin additivity")
    z, z0 = a + b * margin, a + b * contributions[:, -1]
    p_now, p_base = calibrated(margin, a, b), calibrated(contributions[:, -1], a, b)
    gap = z - z0
    slope = np.where(np.abs(gap) > 1e-9, (p_now - p_base) / np.where(gap == 0, 1, gap), p_base * (1 - p_base))
    labels = np.asarray([driver_group(n) for n in names])
    grouped = {g: contributions[:, :-1][:, labels == g].sum(axis=1) * b * slope for g in dict.fromkeys(labels)}
    feature_pp = contributions[:, :-1] * (b * slope)[:, None]
    return p_now, p_base, grouped, feature_pp


def drivers_table(ids, probability, base, grouped, feature_pp, names, top=3):
    table = pd.DataFrame({"encounter_num": ids, "predicted_probability": probability, "baseline_probability": base})
    for g, values in grouped.items():
        table[f"driver_pp__{g}"] = values
    order = np.argsort(-np.abs(feature_pp), axis=1)[:, :top]
    table["top_feature_drivers"] = ["; ".join(f"{names[j]} {feature_pp[i, j] * 100:+.2f}pp" for j in row)
                                    for i, row in enumerate(order)]
    group_names = list(grouped)
    stacked = np.column_stack([grouped[g] for g in group_names])
    best = np.argsort(-np.abs(stacked), axis=1)[:, :top]
    table["top_group_drivers"] = ["; ".join(f"{group_names[j]} {stacked[i, j] * 100:+.2f}pp" for j in row)
                                  for i, row in enumerate(best)]
    return table


def chosen_calibration(manifest, calibration_part=None):
    """The calibrators fit on one validation segment (for cross-fitted scoring), or the pooled ones."""
    if calibration_part is None:
        return manifest["calibration"]
    return manifest["calibration_by_part"][part_key(calibration_part)]


def predict_all(artifact, data, part, out_dir, bge_dir=None, threads=3, shap=True, as_of=AS_OF_HOURS,
                calibration_part=None, embed_cache=None):
    artifact, out_dir = Path(artifact), Path(out_dir)
    manifest = json.loads((artifact / "manifest.json").read_text())
    if manifest["schema_version"] != 4:
        raise ValueError("Artifact was built by an older kit; retrain it")
    if manifest.get("kind") == "friend":
        import friend

        return friend.predict(artifact, data, part, out_dir, threads, shap, as_of, calibration_part)
    spec = {k: set(v) if k in ("extras", "drop_groups", "exclude") else v for k, v in manifest["spec"].items()}
    names = manifest["features"]
    d = load(data, part)
    import joblib

    fitted = joblib.load(artifact / "text_models.joblib")
    vectors = {}
    if "bge" in spec.get("extras", ()):
        if bge_dir is None or p.fingerprints(bge_dir) != manifest["encoder_sha256"]:
            raise ValueError("Supply the same local BGE checkpoint and tokenizer used during training")
        texts = collect_texts(documents(d, exclusions(spec)), spec)
        vectors = embed_texts(texts, bge_dir, threads, embed_cache)
    scores = score_text(d, spec, fitted, vectors)
    booster = xgb.Booster(params={"nthread": threads})
    booster.load_model(artifact / "booster.json")
    out_dir.mkdir(parents=True, exist_ok=True)
    for hours in as_of:
        cutoff = np.full(len(d["ids"]), float(hours))  # a per-encounter array works the same way
        table = with_text(frame(d, manifest["vocab"], cutoff), d, scores, cutoff)
        if any(n not in table for n in names):
            raise ValueError("Feature schema is incompatible with the artifact")
        X = table[names].to_numpy(np.float32)
        if booster.num_features() != X.shape[1]:
            raise ValueError("Booster width does not match preprocessing")
        a, b = calibration_at(chosen_calibration(manifest, calibration_part), cutoff)
        probability = calibrated(booster.inplace_predict(X, predict_type="margin").astype(np.float64), a, b)
        if not np.all(np.isfinite(probability) & (0 <= probability) & (probability <= 1)):
            raise ValueError("Out-of-range or nonfinite predictions")
        stage = label(hours)
        pd.DataFrame({"encounter_num": d["ids"], "predicted_probability": probability}) \
            .to_csv(out_dir / f"{stage}.csv", index=False)
        if shap:
            now, base, grouped, feature_pp = explain(booster, X, a, b, names, threads)
            if not np.allclose(now, probability, atol=1e-9):
                raise ValueError("Explanation probability differs from the prediction")
            drivers_table(d["ids"], probability, base, grouped, feature_pp, names) \
                .to_csv(out_dir / f"{stage}_drivers.csv", index=False)
        print(f"{manifest['model']} {stage}: wrote {len(d['ids'])} predictions" + (" and drivers" if shap else ""))
