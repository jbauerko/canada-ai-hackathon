#!/usr/bin/env python3
"""
stage1/core/hdn/schema.py -- the CONFIRMED official relational schema,
spelled exactly as the organisers spell it (including the typos), plus the
verified alias table the loader accepts.

Contract:
    TABLES: {canonical filename stem: [columns]} -- exact official names.
    FILE_ALIASES / COLUMN_ALIASES: alternate spellings -> official names.
    resolve_table(stem) / resolve_column(table, name) -> official name | None
Raw CSVs are NEVER rewritten; aliases are applied in memory only.
Laboratory numeric columns are UNSUPPORTED until the data dictionary
confirms them (LAB_NUMERIC_CANDIDATES are recognised but ignored unless
`FeatureConfig.numeric_labs` is switched on).
HDN-safe: stdlib only.

Self-test:  .venv/bin/python -m stage1.core.hdn.schema
"""

TABLES = {
    "admission_reason": ["encounter_num", "admission_reason"],
    "comorbities": ["encounter_num", "comorbities"],
    "ecg": ["encounter_num", "performed_date_time", "rhythm", "st_segment",
            "t_wave", "q_wave", "affected_region", "conductoion_abnormality"],
    "encounters": ["encounter_num", "hospital_num", "presentation_time",
                   "age", "sex", "income_quintile"],
    "imaging": ["encounter_num", "order_id", "modality", "order_time"],
    "labels": ["encounter_num", "label"],
    "labs": ["encounter_num", "lab_id", "test_name"],
    "preseting_complaint": ["encounter_num", "complaint_text"],
    "vitals": ["encounter_num", "measurement_time", "vital_type", "value",
               "unit"],
}
REQUIRED = {"encounters"}                       # everything else optional
FILE_ALIASES = {
    "admission_reasons": "admission_reason",
    "comorbidities": "comorbities", "comorbidity": "comorbities",
    "presenting_complaint": "preseting_complaint",
    "presenting_complaints": "preseting_complaint",
    "preseting_complaints": "preseting_complaint",
    "imaging_orders": "imaging", "lab": "labs", "vital": "vitals",
}
COLUMN_ALIASES = {
    "comorbities": {"comorbidities": "comorbities",
                    "comorbidity": "comorbities"},
    "ecg": {"conduction_abnormality": "conductoion_abnormality",
            "conductionabnormality": "conductoion_abnormality",
            "performed_datetime": "performed_date_time"},
    "preseting_complaint": {"complaint": "complaint_text"},
    "admission_reason": {"reason": "admission_reason"},
}
LAB_NUMERIC_CANDIDATES = ("value", "result", "result_value", "unit",
                          "units", "measurement_time", "result_time")
SPLITS = ("train", "val", "test")


def resolve_table(stem: str) -> str | None:
    s = stem.lower().replace("-", "_")
    s = FILE_ALIASES.get(s, s)
    return s if s in TABLES else None


def resolve_column(table: str, name: str) -> str | None:
    n = name.strip().lower()
    n = COLUMN_ALIASES.get(table, {}).get(n, n)
    return n if n in TABLES[table] else None
