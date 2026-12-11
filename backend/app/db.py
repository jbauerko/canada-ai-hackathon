"""SQLite persistence layer: connections, versioned migrations, integrity checks.

Design rules:
- One short-lived connection per unit of work (sqlite3 connections are not shared across threads); WAL mode lets
  readers proceed while a writer commits.
- Explicit transactions: `transaction()` opens BEGIN IMMEDIATE for writes (concurrent writers queue on the busy
  timeout instead of failing mid-transaction) and always commits or rolls back as one unit.
- Constraints live in the schema (NOT NULL, CHECK, foreign keys with cascade, unique indexes), so bad data is
  rejected by the database no matter which code path writes it.
- Migrations are append-only and checksummed: editing an applied migration, or opening a database written by a
  newer version of the app, is refused instead of silently diverging.
"""
from __future__ import annotations

import hashlib
import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 5000

# Version 1: patients, their timeline and risk, and the structured clinical record.
SCHEMA_V1 = """
CREATE TABLE patients (
    id               TEXT PRIMARY KEY CHECK (length(id) = 32),
    source           TEXT NOT NULL DEFAULT 'app' CHECK (length(source) > 0),
    source_ref       TEXT CHECK (source_ref IS NULL OR length(source_ref) > 0),
    name             TEXT CHECK (name IS NULL OR length(trim(name)) > 0),
    age              INTEGER CHECK (age IS NULL OR age BETWEEN 0 AND 130),
    sex              TEXT CHECK (sex IS NULL OR sex IN ('male', 'female')),
    hospital_num     INTEGER CHECK (hospital_num IS NULL OR hospital_num > 0),
    admission_reason TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    -- records created in the app have no external reference; every imported record must have one
    CHECK ((source = 'app') = (source_ref IS NULL))
);
CREATE UNIQUE INDEX ux_patients_source_ref ON patients (source, source_ref) WHERE source_ref IS NOT NULL;
CREATE INDEX ix_patients_updated ON patients (updated_at DESC);
CREATE INDEX ix_patients_name ON patients (name COLLATE NOCASE);

CREATE TABLE entries (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    id         TEXT NOT NULL UNIQUE CHECK (length(id) = 32),
    patient_id TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    type       TEXT NOT NULL CHECK (type IN ('intake', 'visit', 'lab', 'diagnostic')),
    title      TEXT NOT NULL,
    content    TEXT NOT NULL CHECK (length(trim(content)) > 0),
    language   TEXT CHECK (language IS NULL OR length(language) = 2),
    created_at TEXT NOT NULL
);
CREATE INDEX ix_entries_patient ON entries (patient_id, seq);
CREATE UNIQUE INDEX ux_entries_one_intake ON entries (patient_id) WHERE type = 'intake';

CREATE TABLE risk_factors (
    patient_id TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    key        TEXT NOT NULL,
    present    INTEGER NOT NULL CHECK (present IN (0, 1)),
    value      TEXT,
    quote      TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (patient_id, key),
    -- provenance guarantee: a factor is only present when it carries verbatim evidence
    CHECK (present = 0 OR (quote IS NOT NULL AND length(trim(quote)) > 0))
) WITHOUT ROWID;

CREATE TABLE risk_assessments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id     TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    score          REAL NOT NULL CHECK (score BETWEEN 0 AND 1),
    ci_lower       REAL NOT NULL CHECK (ci_lower BETWEEN 0 AND 1),
    ci_upper       REAL NOT NULL CHECK (ci_upper BETWEEN 0 AND 1),
    drivers        TEXT NOT NULL CHECK (json_valid(drivers)),
    imputed_fields TEXT NOT NULL CHECK (json_valid(imputed_fields)),
    model          TEXT NOT NULL CHECK (length(model) > 0),
    assessed_at    TEXT NOT NULL,
    CHECK (ci_lower <= ci_upper)
);
CREATE INDEX ix_risk_patient ON risk_assessments (patient_id, id DESC);

-- Structured clinical record. Times are hours from presentation, as in the source data.
CREATE TABLE patient_conditions (
    patient_id TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    condition  TEXT NOT NULL CHECK (length(condition) > 0),
    PRIMARY KEY (patient_id, condition)
) WITHOUT ROWID;

CREATE TABLE vitals (
    id                 INTEGER PRIMARY KEY,
    patient_id         TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    hours_from_admission REAL NOT NULL CHECK (hours_from_admission >= 0),
    heart_rate         REAL CHECK (heart_rate IS NULL OR heart_rate > 0),
    systolic_bp        REAL CHECK (systolic_bp IS NULL OR systolic_bp > 0),
    diastolic_bp       REAL CHECK (diastolic_bp IS NULL OR diastolic_bp > 0),
    oxygen_saturation  REAL CHECK (oxygen_saturation IS NULL OR oxygen_saturation BETWEEN 0 AND 100),
    respiratory_rate   REAL CHECK (respiratory_rate IS NULL OR respiratory_rate > 0),
    temperature_c      REAL CHECK (temperature_c IS NULL OR temperature_c BETWEEN 20 AND 50)
);
CREATE INDEX ix_vitals_patient ON vitals (patient_id, hours_from_admission);

CREATE TABLE lab_results (
    id                 INTEGER PRIMARY KEY,
    patient_id         TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    lab_name           TEXT NOT NULL CHECK (length(lab_name) > 0),
    hours_from_admission REAL NOT NULL CHECK (hours_from_admission >= 0),
    value              REAL NOT NULL
);
CREATE INDEX ix_labs_patient ON lab_results (patient_id, lab_name, hours_from_admission);

CREATE TABLE ecg_findings (
    id                 INTEGER PRIMARY KEY,
    patient_id         TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    hours_from_admission REAL NOT NULL CHECK (hours_from_admission >= 0),
    finding            TEXT NOT NULL CHECK (length(finding) > 0)
);
CREATE INDEX ix_ecg_patient ON ecg_findings (patient_id, hours_from_admission);

CREATE TABLE imaging_orders (
    id                 INTEGER PRIMARY KEY,
    patient_id         TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    hours_from_admission REAL NOT NULL CHECK (hours_from_admission >= 0),
    order_name         TEXT NOT NULL CHECK (length(order_name) > 0)
);
CREATE INDEX ix_imaging_patient ON imaging_orders (patient_id, hours_from_admission);
"""

# Version 2: the original complaint text (the models read it directly) and precomputed model predictions.
SCHEMA_V2 = """
ALTER TABLE patients ADD COLUMN presenting_complaint TEXT;

-- One row per patient, model and cutoff hour; recomputing replaces the row. The ground-truth outcome is
-- deliberately NOT stored anywhere in this database.
CREATE TABLE model_predictions (
    id              INTEGER PRIMARY KEY,
    patient_id      TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    model           TEXT NOT NULL CHECK (length(model) > 0),
    cutoff_hours    REAL NOT NULL CHECK (cutoff_hours BETWEEN 0 AND 6),
    probability     REAL NOT NULL CHECK (probability BETWEEN 0 AND 1),
    baseline        REAL NOT NULL CHECK (baseline BETWEEN 0 AND 1),
    group_drivers   TEXT NOT NULL CHECK (json_valid(group_drivers)),
    top_features    TEXT NOT NULL CHECK (json_valid(top_features)),
    artifact_sha256 TEXT NOT NULL CHECK (length(artifact_sha256) = 64),
    computed_at     TEXT NOT NULL,
    UNIQUE (patient_id, model, cutoff_hours)
);
CREATE INDEX ix_predictions_model ON model_predictions (model, cutoff_hours);
"""

SCHEMA_V3 = """
-- Version 3: store each patient's RAW data in the shape the Second Look models were trained on (the HDN tables),
-- with their category vocabularies and units enforced by the database. Computed features are never stored.
-- Imported patients were built in the previous (source-dataset) shape and are derived data: they are removed here and
-- must be re-imported. Patients created in the app are untouched.
DELETE FROM patients WHERE source != 'app';
DROP TABLE patient_conditions;
DROP TABLE vitals;
DROP TABLE lab_results;
DROP TABLE ecg_findings;
DROP TABLE imaging_orders;

ALTER TABLE patients ADD COLUMN presentation_time TEXT CHECK (presentation_time IS NULL OR presentation_time GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]Z');
ALTER TABLE patients ADD COLUMN income_quintile INTEGER CHECK (income_quintile IS NULL OR income_quintile BETWEEN 1 AND 5);

CREATE TABLE comorbidities (
    patient_id  TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    comorbidity TEXT NOT NULL CHECK (comorbidity IN ('AIDS/HIV', 'Cerebrovascular disease', 'Chronic kidney disease', 'Chronic pulmonary disease, including COPD', 'Congestive heart failure', 'Dementia', 'Diabetes', 'Hemiplegia or paraplegia', 'Malignancy', 'Mild liver disease', 'Moderate or severe liver disease', 'Peptic ulcer disease', 'Peripheral vascular disease', 'Rheumatic/connective-tissue disease')),
    PRIMARY KEY (patient_id, comorbidity)
) WITHOUT ROWID;

CREATE TABLE admission_reasons (
    patient_id       TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    admission_reason TEXT NOT NULL CHECK (admission_reason IN ('Abdominal pain', 'Chest discomfort', 'Chills', 'Cough', 'Diarrhea', 'Fatigue or weakness', 'Feeling feverish', 'Heartburn', 'Leg swelling', 'Lightheadedness', 'Nausea', 'Palpitations', 'Reduced exercise tolerance', 'Reduced urine output', 'Shortness of breath', 'Sweating', 'Vomiting')),
    PRIMARY KEY (patient_id, admission_reason)
) WITHOUT ROWID;

-- ECG columns are NULL when unknown. The raw data's own "None" (no affected region, no conduction abnormality) is a
-- real value and is kept distinct from NULL.
CREATE TABLE ecg (
    id                  INTEGER PRIMARY KEY,
    patient_id          TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    performed_date_time TEXT NOT NULL CHECK (performed_date_time GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]Z'),
    rhythm TEXT CHECK (rhythm IS NULL OR rhythm IN ('Atrial fibrillation', 'Normal sinus', 'Sinus bradycardia', 'Sinus tachycardia')),
    st_segment TEXT CHECK (st_segment IS NULL OR st_segment IN ('Depression', 'Elevation', 'Normal')),
    t_wave TEXT CHECK (t_wave IS NULL OR t_wave IN ('Inverted', 'Nonspecific abnormality', 'Normal', 'Peaked')),
    q_wave TEXT CHECK (q_wave IS NULL OR q_wave IN ('Normal', 'Pathological')),
    affected_region TEXT CHECK (affected_region IS NULL OR affected_region IN ('Anterior', 'Diffuse', 'Inferior', 'Lateral', 'None')),
    conduction_abnormality TEXT CHECK (conduction_abnormality IS NULL OR conduction_abnormality IN ('LBBB', 'None', 'RBBB')),
    CHECK (rhythm IS NOT NULL OR st_segment IS NOT NULL OR t_wave IS NOT NULL OR q_wave IS NOT NULL
           OR affected_region IS NOT NULL OR conduction_abnormality IS NOT NULL)
);
CREATE INDEX ix_ecg_patient ON ecg (patient_id, performed_date_time);

CREATE TABLE vitals (
    id               INTEGER PRIMARY KEY,
    patient_id       TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    measurement_time TEXT NOT NULL CHECK (measurement_time GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]Z'),
    vital_type       TEXT NOT NULL CHECK (vital_type IN ('dbp', 'hr', 'respiratory_rate', 'sbp', 'temperature')),
    value            REAL NOT NULL CHECK (value > 0),
    unit             TEXT NOT NULL,
    CHECK ((vital_type = 'dbp' AND unit = 'mmHg')
        OR (vital_type = 'hr' AND unit = 'bpm')
        OR (vital_type = 'respiratory_rate' AND unit = 'breaths/min')
        OR (vital_type = 'sbp' AND unit = 'mmHg')
        OR (vital_type = 'temperature' AND unit = '°C'))
);
CREATE INDEX ix_vitals_patient ON vitals (patient_id, measurement_time);

CREATE TABLE labs (
    id                    INTEGER PRIMARY KEY,
    patient_id            TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    lab_id                TEXT NOT NULL CHECK (length(lab_id) > 0),
    test_name             TEXT NOT NULL CHECK (test_name IN ('High-sensitivity troponin I', 'creatinine', 'glucose', 'haemoglobin', 'potassium', 'sodium', 'urea', 'wbc')),
    value                 REAL NOT NULL CHECK (value >= 0),
    unit                  TEXT NOT NULL,
    collection_time       TEXT NOT NULL CHECK (collection_time GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]Z'),
    result_available_time TEXT NOT NULL CHECK (result_available_time GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]Z'),
    UNIQUE (patient_id, lab_id),
    CHECK (result_available_time >= collection_time),
    CHECK ((test_name = 'High-sensitivity troponin I' AND unit = 'ng/L')
        OR (test_name = 'creatinine' AND unit = 'umol/L')
        OR (test_name = 'glucose' AND unit = 'mmol/L')
        OR (test_name = 'haemoglobin' AND unit = 'g/L')
        OR (test_name = 'potassium' AND unit = 'mmol/L')
        OR (test_name = 'sodium' AND unit = 'mmol/L')
        OR (test_name = 'urea' AND unit = 'mmol/L')
        OR (test_name = 'wbc' AND unit = '10^9/L'))
);
CREATE INDEX ix_labs_patient ON labs (patient_id, test_name, collection_time);

CREATE TABLE imaging (
    id         INTEGER PRIMARY KEY,
    patient_id TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    order_id   TEXT NOT NULL CHECK (length(order_id) > 0),
    modality   TEXT NOT NULL CHECK (modality IN ('CT', 'Echocardiography', 'MRI', 'Ultrasound', 'X-ray')),
    order_time TEXT NOT NULL CHECK (order_time GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]Z'),
    UNIQUE (patient_id, order_id)
);
CREATE INDEX ix_imaging_patient ON imaging (patient_id, order_time);
"""

# Version 4: SMS alerting — one row per fired rule evaluation, with the send outcome.
SCHEMA_V4 = """
CREATE TABLE alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id        TEXT NOT NULL UNIQUE CHECK (length(alert_id) = 32),
    patient_id      TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    score_before    REAL CHECK (score_before IS NULL OR score_before BETWEEN 0 AND 1),
    score_after     REAL NOT NULL CHECK (score_after BETWEEN 0 AND 1),
    score_threshold REAL NOT NULL CHECK (score_threshold BETWEEN 0 AND 1),
    trigger_title   TEXT NOT NULL CHECK (length(trigger_title) > 0),
    message         TEXT NOT NULL CHECK (length(message) > 0),
    status          TEXT NOT NULL CHECK (status IN ('sent', 'failed', 'skipped')),
    error           TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX ix_alerts_patient ON alerts (patient_id, id DESC);
"""

# Version 5: the narrow-vs-embedding disagreement, cached when predictions are stored so it can be parsed as its own flag
# (for example by a reranker) without recomputing it from probabilities.
SCHEMA_V5 = """
CREATE TABLE model_flags (
    id                    INTEGER PRIMARY KEY,
    patient_id            TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    cutoff_hours          REAL NOT NULL CHECK (cutoff_hours BETWEEN 0 AND 6),
    investigate_threshold REAL NOT NULL CHECK (investigate_threshold > 0 AND investigate_threshold < 1),
    disagreement_margin   REAL NOT NULL CHECK (disagreement_margin > 0 AND disagreement_margin < 1),
    embedding_probability REAL NOT NULL CHECK (embedding_probability BETWEEN 0 AND 1),
    narrow_probability    REAL NOT NULL CHECK (narrow_probability BETWEEN 0 AND 1),
    embedding_flagged     INTEGER NOT NULL CHECK (embedding_flagged IN (0, 1)),
    narrow_flagged        INTEGER NOT NULL CHECK (narrow_flagged IN (0, 1)),
    delta                 REAL NOT NULL,
    narrow_exceeds        INTEGER NOT NULL CHECK (narrow_exceeds IN (0, 1)),
    kind                  TEXT NOT NULL CHECK (kind IN ('none', 'narrow_exceeds', 'narrow_only', 'embedding_only')),
    raises_flag           INTEGER NOT NULL CHECK (raises_flag IN (0, 1)),
    computed_at           TEXT NOT NULL,
    UNIQUE (patient_id, cutoff_hours)
);
CREATE INDEX ix_flags_kind ON model_flags (kind, cutoff_hours);
"""

SCHEMA_V6 = """
CREATE TABLE triage_assessments (
    entry_id              TEXT PRIMARY KEY REFERENCES entries (id) ON DELETE CASCADE,
    assessed_at           TEXT NOT NULL,
    complaint             TEXT,
    narrative             TEXT,
    medical_history       TEXT NOT NULL CHECK (json_valid(medical_history) AND json_type(medical_history) = 'array'),
    medications           TEXT NOT NULL CHECK (json_valid(medications) AND json_type(medications) = 'array'),
    allergies             TEXT,
    social_history        TEXT,
    family_history        TEXT,
    other_findings        TEXT,
    oxygen_saturation     REAL CHECK (oxygen_saturation BETWEEN 0 AND 100),
    additional_findings   TEXT NOT NULL CHECK (json_valid(additional_findings) AND json_type(additional_findings) = 'array'),
    source_text           TEXT
);
"""

SCHEMA_V7 = """
ALTER TABLE vitals ADD COLUMN triage_entry_id TEXT REFERENCES triage_assessments (entry_id) ON DELETE CASCADE;
CREATE INDEX ix_vitals_triage_entry ON vitals (triage_entry_id) WHERE triage_entry_id IS NOT NULL;
"""

SCHEMA_V8 = """
CREATE TABLE review_events (
    id INTEGER PRIMARY KEY,
    patient_id TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('review', 'acknowledge', 'escalate', 'return_to_queue', 'left')),
    operator_label TEXT NOT NULL,
    reason TEXT,
    effective_at TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    model_probability REAL,
    model_cutoff_hours REAL,
    model_artifact TEXT
);
CREATE INDEX ix_review_patient_time ON review_events (patient_id, effective_at DESC, id DESC);
CREATE TABLE score_jobs (
    patient_id TEXT PRIMARY KEY REFERENCES patients (id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'ready', 'failed')),
    updated_at TEXT NOT NULL
);
"""

SCHEMA_V9 = """
ALTER TABLE review_events ADD COLUMN clinician_confirmed_mi INTEGER CHECK (clinician_confirmed_mi IN (0, 1));
ALTER TABLE review_events ADD COLUMN received_mi_attention INTEGER CHECK (received_mi_attention IN (0, 1));
"""

# Version 10 lets an entry have the type "other" (a free-text note). SQLite cannot alter a CHECK constraint, and
# rebuilding `entries` would cascade-delete every table that references it, so the constraint's text is edited in
# place (the documented writable_schema route: it changes no on-disk row format). The SQL below only fixes the checksum;
# MIGRATION_HOOKS holds the code that runs.
SCHEMA_V10 = "-- entries.type accepts 'other' (applied by MIGRATION_HOOKS[10])"


def _allow_other_entries(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'entries'").fetchone()
    if row is None or "'other'" in row["sql"]:
        return
    old = "'intake', 'visit', 'lab', 'diagnostic')"
    if old not in row["sql"]:
        raise SchemaError("The entries table has an unexpected type constraint; cannot add 'other'")
    conn.execute("PRAGMA writable_schema = ON")
    conn.execute("UPDATE sqlite_master SET sql = replace(sql, ?, ?) WHERE type = 'table' AND name = 'entries'",
                 (old, "'intake', 'visit', 'lab', 'diagnostic', 'other')"))
    version = conn.execute("PRAGMA schema_version").fetchone()[0]
    conn.execute(f"PRAGMA schema_version = {version + 1}")
    conn.execute("PRAGMA writable_schema = OFF")


# Version 11 persists generated guideline context and next steps, keyed by a fingerprint of their inputs, so a
# patient's guideline panel loads from the database instead of calling the model again after a restart.
SCHEMA_V11 = """
CREATE TABLE context_cache (
    patient_id  TEXT NOT NULL REFERENCES patients (id) ON DELETE CASCADE,
    namespace   TEXT NOT NULL CHECK (length(namespace) > 0),
    fingerprint TEXT NOT NULL CHECK (length(fingerprint) = 64),
    payload     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (patient_id, namespace)
);
"""

# Version 12 moves risk-factor stamps into the clinical time domain: the intake's information was
# recorded at the chart's presentation (a triage sheet's time) or the intake's own time, never at
# the wall clock of the write. Timestamp-based conflict resolution and the as-of filters compare
# clinical times from here on; every existing factor moves back to its chart's anchor moment.
SCHEMA_V12 = """
UPDATE risk_factors SET updated_at = COALESCE(
    (SELECT presentation_time FROM patients WHERE id = risk_factors.patient_id),
    (SELECT created_at FROM entries WHERE patient_id = risk_factors.patient_id AND type = 'intake'),
    (SELECT created_at FROM patients WHERE id = risk_factors.patient_id));
"""


# Append-only. Never edit an entry that has shipped; add a new version instead.
MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "initial_schema", SCHEMA_V1),
    (2, "model_predictions", SCHEMA_V2),
    (3, "raw_hdn_tables", SCHEMA_V3),
    (4, "sms_alerts", SCHEMA_V4),
    (5, "model_flags", SCHEMA_V5),
    (6, "triage_assessments", SCHEMA_V6),
    (7, "triage_vitals", SCHEMA_V7),
    (8, "review_queue", SCHEMA_V8),
    (9, "review_outcomes", SCHEMA_V9),
    (10, "entry_type_other", SCHEMA_V10),
    (11, "context_cache", SCHEMA_V11),
    (12, "factor_clinical_stamps", SCHEMA_V12),
]
MIGRATION_HOOKS = {10: _allow_other_entries}


class SchemaError(RuntimeError):
    """The database cannot be used safely by this version of the app."""


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a connection with this app's safety settings. Callers own closing it."""
    conn = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA synchronous = NORMAL")  # safe with WAL: a crash can lose at most the last commit
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection, write: bool = True) -> Iterator[sqlite3.Connection]:
    """Run a block as one atomic unit. Writes take the write lock up front (BEGIN IMMEDIATE); reads get a
    consistent snapshot across several queries."""
    conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def _reconcile_alert_migration(conn: sqlite3.Connection, path: str | Path) -> None:
    """Upgrade databases created before branch integration inserted SMS alerts at version 4."""
    with transaction(conn):
        rows = conn.execute("SELECT version, name, checksum FROM schema_migrations ORDER BY version").fetchall()
        if len(rows) < 4 or rows[3]["name"] != "model_flags":
            return
        # Require an exact prefix of the old journal before touching it. The
        # schemas used in versions 4–8 are identical to current versions 5–9.
        legacy = [
            (version if version < 4 else version - 1, name, _checksum(sql))
            for version, name, sql in MIGRATIONS if version != 4
        ]
        if [tuple(row) for row in rows] != legacy[:len(rows)]:
            raise SchemaError(f"{path} has an unrecognized pre-alert migration history")
        for version in range(len(rows), 3, -1):
            conn.execute("UPDATE schema_migrations SET version = ? WHERE version = ?", (version + 1, version))
        for statement in _statements(SCHEMA_V4):
            conn.execute(statement)
        conn.execute(
            "INSERT INTO schema_migrations (version, name, checksum, applied_at) "
            "VALUES (4, 'sms_alerts', ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))",
            (_checksum(SCHEMA_V4),),
        )
        logger.info("Reconciled the pre-alert migration history for %s", path)


def migrate(path: str | Path) -> int:
    """Create the database if needed and apply pending migrations, each atomically. Returns the schema version."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")  # persistent: stored in the database file
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        version_four = conn.execute("SELECT name FROM schema_migrations WHERE version = 4").fetchone()
        if version_four and version_four["name"] == "model_flags":
            _reconcile_alert_migration(conn, path)
        applied = {row["version"]: row for row in conn.execute("SELECT * FROM schema_migrations")}
        known = {version for version, _, _ in MIGRATIONS}
        newer = sorted(set(applied) - known)
        if newer:
            raise SchemaError(f"{path} has migrations {newer} from a newer version of the app; refusing to open it")
        for version, name, sql in MIGRATIONS:
            if version in applied:
                if applied[version]["checksum"] != _checksum(sql):
                    raise SchemaError(f"Migration {version} ({name}) was edited after it was applied to {path}")
                continue
            with transaction(conn):
                if version in MIGRATION_HOOKS:
                    MIGRATION_HOOKS[version](conn)
                for statement in _statements(sql):
                    conn.execute(statement)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, checksum, applied_at) "
                    "VALUES (?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))",
                    (version, name, _checksum(sql)),
                )
            logger.info("Applied migration %d (%s)", version, name)
        return max(known)
    finally:
        conn.close()


def _statements(script: str) -> list[str]:
    """Split a script into statements without sqlite3.executescript, which would commit our transaction."""
    out, buffer = [], ""
    for line in script.splitlines():
        stripped = line.split("--", 1)[0].rstrip()
        if not stripped.strip():
            continue
        buffer += stripped + "\n"
        if sqlite3.complete_statement(buffer):
            out.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        raise SchemaError("Migration ends in an incomplete statement")
    return out


def check_integrity(path: str | Path) -> None:
    """Fail fast on a corrupt file or on rows that violate a foreign key."""
    conn = connect(path)
    try:
        problems = [row[0] for row in conn.execute("PRAGMA quick_check")]
        if problems != ["ok"]:
            raise SchemaError(f"{path} failed the integrity check: {problems[:3]}")
        orphans = conn.execute("PRAGMA foreign_key_check").fetchall()
        if orphans:
            raise SchemaError(f"{path} has {len(orphans)} rows that violate a foreign key")
    finally:
        conn.close()
