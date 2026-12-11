#!/usr/bin/env python3
"""
stage1/core/hdn/loader.py -- configuration-driven loader for the official
relational CSVs (join key encounter_num).

Three representations are kept apart:
  1. raw relational records   -> `load_split` (this module): validated rows
                                 with official column names, timestamps
                                 parsed, NOTHING aggregated or clipped
  2. canonical observations   -> hdn.canonical
  3. numerical features       -> hdn.features (in memory only)

Validation (never silent): schema/columns, encounter uniqueness, foreign
keys, duplicate rows, timestamp parsing, vital units + plausible ranges,
unfamiliar categories, conflicting observations, missing tables/optional
columns. An invalid value is reported and replaced by None (explicit
missing) -- it is never clipped into range.

Contract:
    load_split(dir, *, numeric_labs=False) -> (Raw, ValidationLog)
      Raw = {"encounters": {num: row}, <other table>: {num: [rows]}}
      rows carry official column names; times are hours from
      presentation_time (float) under key `t_h` (None if unparseable).
    read_labels(dir) -> {num: 0/1}   (the ONLY label reader; HDNVault uses it)
raises: FileNotFoundError when encounters.csv is absent; ValueError on a
duplicate encounter_num.
HDN-safe: stdlib only.

Self-test:  .venv/bin/python -m stage1.core.hdn.loader
"""

import csv
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from schema import (LAB_NUMERIC_CANDIDATES, TABLES,
                                    resolve_column, resolve_table)

TIME_COLUMNS = {"ecg": "performed_date_time", "vitals": "measurement_time",
                "imaging": "order_time"}
# unit -> (canonical unit, converter); plausible ranges in canonical units
VITAL_TYPES = {
    "heart_rate": ("bpm", (20, 250)), "systolic_bp": ("mmHg", (40, 300)),
    "diastolic_bp": ("mmHg", (20, 200)), "respiratory_rate": ("/min", (4, 70)),
    "temperature": ("C", (30, 43)), "oxygen_saturation": ("%", (50, 100)),
}
VITAL_ALIASES = {
    "hr": "heart_rate", "heart rate": "heart_rate", "pulse": "heart_rate",
    "heartrate": "heart_rate", "sbp": "systolic_bp",
    "systolic": "systolic_bp", "systolic blood pressure": "systolic_bp",
    "systolic_blood_pressure": "systolic_bp", "bp_systolic": "systolic_bp",
    "dbp": "diastolic_bp", "diastolic": "diastolic_bp",
    "diastolic blood pressure": "diastolic_bp",
    "diastolic_blood_pressure": "diastolic_bp", "bp_diastolic": "diastolic_bp",
    "rr": "respiratory_rate", "resp_rate": "respiratory_rate",
    "respiratory rate": "respiratory_rate", "temp": "temperature",
    "temperature_c": "temperature", "spo2": "oxygen_saturation",
    "o2_sat": "oxygen_saturation", "o2 saturation": "oxygen_saturation",
    "oxygen saturation": "oxygen_saturation", "sao2": "oxygen_saturation",
}
UNIT_CANON = {"bpm": "bpm", "beats/min": "bpm", "/min": "/min",
              "breaths/min": "/min", "mmhg": "mmHg", "mm hg": "mmHg",
              "c": "C", "°c": "C", "celsius": "C", "f": "F", "°f": "F",
              "fahrenheit": "F", "%": "%", "percent": "%", "fraction": "frac"}


class ValidationLog:
    def __init__(self):
        self.warnings: list[str] = []
        self.counts: Counter = Counter()

    def warn(self, kind: str, msg: str):
        self.counts[kind] += 1
        if self.counts[kind] <= 5:                 # first few examples only
            self.warnings.append(f"{kind}: {msg}")

    def summary(self) -> dict:
        return dict(self.counts)


def parse_time(s):
    if s is None or str(s).strip() == "":
        return None
    try:
        return datetime.fromisoformat(
            str(s).strip().replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _read_csv(path: Path, table: str, log: ValidationLog):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        cols = {}
        for h in rd.fieldnames or []:
            c = resolve_column(table, h)
            if c is None:
                if not (table == "labs" and h.lower() in
                        LAB_NUMERIC_CANDIDATES):
                    log.warn("unknown_column", f"{table}.{h} ignored")
                else:
                    log.warn("unsupported_lab_column", f"labs.{h} ignored")
            else:
                cols[h] = c
        miss = [c for c in TABLES[table] if c not in cols.values()]
        if miss:
            log.warn("missing_column", f"{table} lacks {miss}")
        return [{cols[k]: (v if v != "" else None) for k, v in r.items()
                 if k in cols} for r in rd]


def normalise_vital(vtype, value, unit, log: ValidationLog):
    """-> (canonical type | None, canonical-unit value | None). Out-of-range
    values become None with a warning (never clipped)."""
    t = VITAL_ALIASES.get(str(vtype).strip().lower(),
                          str(vtype).strip().lower())
    if t not in VITAL_TYPES:
        log.warn("unknown_vital_type", repr(vtype))
        return None, None
    try:
        v = float(value)
    except (TypeError, ValueError):
        log.warn("bad_vital_value", f"{vtype}={value!r}")
        return t, None
    u = UNIT_CANON.get(str(unit or "").strip().lower(), VITAL_TYPES[t][0]
                       if unit in (None, "") else None)
    if t == "temperature" and u == "F":
        v, u = (v - 32.0) * 5.0 / 9.0, "C"
    elif t == "oxygen_saturation" and u == "frac" or (
            t == "oxygen_saturation" and 0.3 <= v <= 1.0 and u in (None,)):
        v, u = v * 100.0, "%"
    if u != VITAL_TYPES[t][0]:
        log.warn("unfamiliar_unit", f"{t}: {unit!r}")
        return t, None
    lo, hi = VITAL_TYPES[t][1]
    if not lo <= v <= hi:
        log.warn("implausible_vital", f"{t}={v:g}")
        return t, None
    return t, v


def load_split(d, *, numeric_labs: bool = False, include=None):
    d = Path(d)
    log = ValidationLog()
    files = {}
    for p in d.glob("*.csv"):
        t = resolve_table(p.stem)
        if t:
            files[t] = p
    if "encounters" not in files:
        raise FileNotFoundError(f"{d}: encounters.csv missing")
    raw: dict = {}
    enc_rows = _read_csv(files["encounters"], "encounters", log)
    enc = {}
    for r in enc_rows:
        n = r["encounter_num"]
        if n in enc:
            raise ValueError(f"duplicate encounter_num {n}")
        enc[n] = r
    base = {n: parse_time(r.get("presentation_time")) for n, r in enc.items()}
    for n, b in base.items():
        if b is None:
            log.warn("bad_presentation_time", f"encounter {n}")
    raw["encounters"] = enc
    for t in TABLES:
        if include is not None and t not in include:
            continue
        if t in ("encounters", "labels") or t not in files:
            if t not in files and t != "labels":
                log.warn("missing_table", t)
            continue
        by: dict = {}
        seen = set()
        for r in _read_csv(files[t], t, log):
            n = r.get("encounter_num")
            if n not in enc:
                log.warn("orphan_row", f"{t}: encounter {n}")
                continue
            key = tuple(sorted(r.items()))
            if key in seen:
                log.warn("duplicate_observation", f"{t}: encounter {n}")
                continue
            seen.add(key)
            tc = TIME_COLUMNS.get(t)
            if tc:
                ts = parse_time(r.get(tc))
                if ts is None and r.get(tc) is not None:
                    log.warn("bad_timestamp", f"{t}: {r.get(tc)!r}")
                r["t_h"] = None if ts is None or base[n] is None else \
                    (ts - base[n]).total_seconds() / 3600.0
            if t == "vitals":
                typ, v = normalise_vital(r.get("vital_type"), r.get("value"),
                                         r.get("unit"), log)
                r["vtype"], r["v"] = typ, v
            by.setdefault(n, []).append(r)
        raw[t] = by
    # conflicting observations: same vital type + same time, different value
    for n, rows in raw.get("vitals", {}).items():
        seen = {}
        for r in rows:
            k = (r["vtype"], r["t_h"])
            if k in seen and seen[k] != r["v"]:
                log.warn("conflicting_observation", f"vitals {n} {k}")
            seen[k] = r["v"]
    return raw, log


def read_labels(d) -> dict:
    p = Path(d) / "labels.csv"
    log = ValidationLog()
    rows = _read_csv(p, "labels", log)
    return {r["encounter_num"]: int(float(r["label"])) for r in rows}
