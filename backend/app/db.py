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

# Version 3: evidence extracted from notes for the live model (validated measurements and the encounter record in
# the model's vocabularies, each with its verbatim quote), and the full detail of a live model assessment.
SCHEMA_V3 = """
CREATE TABLE case_evidence (
    patient_id   TEXT PRIMARY KEY REFERENCES patients (id) ON DELETE CASCADE,
    observations TEXT NOT NULL CHECK (json_valid(observations)),
    encounter    TEXT NOT NULL CHECK (json_valid(encounter)),
    updated_at   TEXT NOT NULL
) WITHOUT ROWID;
ALTER TABLE risk_assessments ADD COLUMN detail TEXT CHECK (detail IS NULL OR json_valid(detail));
"""

# Append-only. Never edit an entry that has shipped; add a new version instead.
MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "initial_schema", SCHEMA_V1),
    (2, "model_predictions", SCHEMA_V2),
    (3, "note_evidence", SCHEMA_V3),
]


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
