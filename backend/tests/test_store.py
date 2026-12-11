"""Patient database tests: schema constraints, atomic writes, merge rules, import, search, concurrency, HTTP API.

Run from backend/:  python -m unittest discover -s tests -v
No network and no Cohere key needed: extraction is replaced with hand-built results.
"""
import csv
from collections import Counter
import sqlite3
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, db, gemmi_mapping, hdn_schema, importer, ml_tool  # noqa: E402
from app.case_store import CaseNotFound, CaseStore  # noqa: E402
from app.vocabulary import TriageCategories  # noqa: E402
from app.schemas import (  # noqa: E402
    Entry, EntryType, ExtractedFactor, Extraction, PatientProfile, RISK_FACTOR_KEYS,
    TriageAssessmentInput, utcnow,
)
from datetime import datetime, timedelta, timezone  # noqa: E402


def extraction(factors=(), **fields) -> Extraction:
    """Extraction with the given (key, present, quote) factors and every other key not mentioned."""
    given = {k: ExtractedFactor(key=k, present=p, value=k if p else None, quote=q) for k, p, q in factors}
    return Extraction(
        risk_factors=[given.get(k, ExtractedFactor(key=k, present=False)) for k in RISK_FACTOR_KEYS], **fields)


def entry(content="chest pain", type_=EntryType.intake, language=None, created_at=None) -> Entry:
    return Entry(entry_id=uuid.uuid4().hex, type=type_, title="t", content=content, language=language,
                 created_at=created_at or utcnow())


class DatabaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "p.sqlite3")
        self.store = CaseStore(self.path)
        self.store.init()

    def tearDown(self):
        self.tmp.cleanup()

    def count(self, table):
        conn = db.connect(self.path)
        try:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            conn.close()

    def make(self, note="chest pain", **profile):
        return self.store.create_case(PatientProfile(**profile), entry(note), extraction(), ml_tool.assess)


class MigrationTests(DatabaseCase):
    def test_init_is_idempotent_and_sets_pragmas(self):
        self.assertEqual(self.store.init(), db.MIGRATIONS[-1][0])
        conn = db.connect(self.path)
        try:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0], len(db.MIGRATIONS))
        finally:
            conn.close()

    def test_edited_migration_is_refused(self):
        conn = db.connect(self.path)
        conn.execute("UPDATE schema_migrations SET checksum = 'tampered'")
        conn.close()
        with self.assertRaises(db.SchemaError):
            db.migrate(self.path)

    def test_applied_triage_migration_can_upgrade_to_linked_vitals(self):
        path = Path(self.tmp.name) / "legacy-triage.sqlite3"
        with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:6]):
            self.assertEqual(db.migrate(path), 6)

        conn = db.connect(path)
        try:
            checksum = conn.execute("SELECT checksum FROM schema_migrations WHERE version = 6").fetchone()[0]
            self.assertEqual(checksum, "c96da3fe70a4d1e6a492c24806202a7d4f067259979bc6a954189e3eab311304")
            self.assertGreaterEqual(db.migrate(path), 7)
            self.assertIn("triage_entry_id", {row["name"] for row in conn.execute("PRAGMA table_info(vitals)")})
            self.assertIn("ix_vitals_triage_entry", {row["name"] for row in conn.execute("PRAGMA index_list(vitals)")})
        finally:
            conn.close()

    def test_pre_alert_review_board_database_upgrades_in_place(self):
        path = Path(self.tmp.name) / "pre-alerts.sqlite3"
        legacy = [
            (version if version < 4 else version - 1, name, sql)
            for version, name, sql in db.MIGRATIONS if version != 4
        ]
        with mock.patch.object(db, "MIGRATIONS", legacy):
            self.assertEqual(db.migrate(path), len(legacy))
            patient = CaseStore(str(path)).create_case(PatientProfile(name="Kept"), entry(), extraction(), ml_tool.assess)

        self.assertEqual(db.migrate(path), db.MIGRATIONS[-1][0])
        self.assertEqual(db.migrate(path), db.MIGRATIONS[-1][0])
        store = CaseStore(str(path))
        self.assertEqual(store.get(patient.case_id).profile.name, "Kept")
        self.assertEqual(store.list_alerts(patient.case_id), [])
        db.check_integrity(path)

    def test_database_from_a_newer_app_is_refused(self):
        conn = db.connect(self.path)
        conn.execute("INSERT INTO schema_migrations VALUES (99, 'future', 'x', 'now')")
        conn.close()
        with self.assertRaises(db.SchemaError):
            db.migrate(self.path)

    def test_factor_stamps_move_to_clinical_times_on_upgrade(self):
        path = Path(self.tmp.name) / "legacy-stamps.sqlite3"
        with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:11]):
            self.assertEqual(db.migrate(path), 11)
        conn = db.connect(path)
        try:
            patient = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO patients (id, source, source_ref, name, age, sex, hospital_num, "
                "created_at, updated_at, presentation_time) VALUES (?, 'app', NULL, 'A', 60, 'male', 1, 't', 't', ?)",
                (patient, "2024-01-01T08:00:00Z"))
            conn.execute(
                "INSERT INTO risk_factors (patient_id, key, present, value, quote, updated_at) "
                "VALUES (?, 'smoking', 1, 'smoking', 'smoker', '2026-12-11T09:00:00Z')", (patient,))
        finally:
            conn.close()

        self.assertEqual(db.migrate(path), db.MIGRATIONS[-1][0])
        conn = db.connect(path)
        try:
            self.assertEqual(conn.execute("SELECT updated_at FROM risk_factors WHERE patient_id = ?",
                                          (patient,)).fetchone()[0], "2024-01-01T08:00:00Z")
        finally:
            conn.close()

    def test_failed_migration_leaves_no_trace(self):
        next_version = db.MIGRATIONS[-1][0] + 1
        bad = [*db.MIGRATIONS, (next_version, "broken", "CREATE TABLE ok_table (x INTEGER);\nCREATE TABLE ok_table (x INTEGER);")]
        with mock.patch.object(db, "MIGRATIONS", bad):
            with self.assertRaises(sqlite3.OperationalError):
                db.migrate(self.path)
        conn = db.connect(self.path)
        try:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
            self.assertNotIn("ok_table", names)
            self.assertEqual(conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], db.MIGRATIONS[-1][0])
        finally:
            conn.close()


class ConstraintTests(DatabaseCase):
    def insert_patient(self, conn, **over):
        row = {"id": uuid.uuid4().hex, "source": "app", "source_ref": None, "name": "A", "age": 50, "sex": "male",
               "hospital_num": 1, "created_at": "t", "updated_at": "t", **over}
        conn.execute("INSERT INTO patients (id, source, source_ref, name, age, sex, hospital_num, created_at, "
                     "updated_at) VALUES (:id, :source, :source_ref, :name, :age, :sex, :hospital_num, "
                     ":created_at, :updated_at)", row)
        return row["id"]

    def test_bad_values_are_rejected_by_the_database(self):
        conn = db.connect(self.path)
        try:
            for over in ({"age": 200}, {"age": -1}, {"sex": "other"}, {"name": "   "}, {"hospital_num": 0},
                         {"id": "short"}, {"source": "gemmi", "source_ref": None},
                         {"source": "app", "source_ref": "5"}):
                with self.subTest(over=over), self.assertRaises(sqlite3.IntegrityError):
                    self.insert_patient(conn, **over)
        finally:
            conn.close()

    def test_provenance_and_integrity_rules(self):
        case = self.make()
        conn = db.connect(self.path)
        try:
            with self.assertRaises(sqlite3.IntegrityError):  # present without a quote
                conn.execute("UPDATE risk_factors SET present = 1, quote = NULL WHERE patient_id = ?", (case.case_id,))
            with self.assertRaises(sqlite3.IntegrityError):  # a second intake note
                conn.execute("INSERT INTO entries (id, patient_id, type, title, content, created_at) "
                             "VALUES (?, ?, 'intake', 't', 'c', 'now')", (uuid.uuid4().hex, case.case_id))
            with self.assertRaises(sqlite3.IntegrityError):  # entry for a patient that does not exist
                conn.execute("INSERT INTO entries (id, patient_id, type, title, content, created_at) "
                             "VALUES (?, ?, 'visit', 't', 'c', 'now')", (uuid.uuid4().hex, uuid.uuid4().hex))
            with self.assertRaises(sqlite3.IntegrityError):  # score outside 0..1
                conn.execute("INSERT INTO risk_assessments (patient_id, score, ci_lower, ci_upper, drivers, "
                             "imputed_fields, model, assessed_at) VALUES (?, 1.5, 0, 1, '[]', '[]', 'm', 'now')",
                             (case.case_id,))
        finally:
            conn.close()

    def test_deleting_a_patient_cascades(self):
        case = self.make()
        conn = db.connect(self.path)
        conn.execute("DELETE FROM patients WHERE id = ?", (case.case_id,))
        conn.close()
        for table in ("entries", "risk_factors", "risk_assessments"):
            self.assertEqual(self.count(table), 0, table)


class StoreTests(DatabaseCase):
    def test_create_and_reload_round_trip(self):
        created = self.store.create_case(
            PatientProfile(name="  Ada  ", age=70, sex="female"), entry("70 y/o, smoker", language=None),
            extraction([("smoking", True, "smoker")], language="en"), ml_tool.assess)
        loaded = self.store.get(created.case_id)
        self.assertEqual(loaded, created)
        self.assertEqual(loaded.profile.name, "Ada")
        self.assertEqual([f.key for f in loaded.risk_factors], list(RISK_FACTOR_KEYS))
        self.assertTrue(next(f for f in loaded.risk_factors if f.key == "smoking").present)
        self.assertEqual(loaded.entries[0].language, "en")
        self.assertIsNotNone(loaded.risk)

    def test_failed_scoring_rolls_everything_back(self):
        def boom(case):
            raise RuntimeError("scorer down")
        with self.assertRaises(RuntimeError):
            self.store.create_case(PatientProfile(), entry(), extraction(), boom)
        self.assertEqual((self.count("patients"), self.count("entries"), self.count("risk_factors")), (0, 0, 0))

        case = self.make()
        with self.assertRaises(RuntimeError):
            self.store.add_entry(case.case_id, entry("more", EntryType.visit),
                                 extraction([("diabetes", True, "more")]), boom)
        after = self.store.get(case.case_id)
        self.assertEqual(len(after.entries), 1)
        self.assertFalse(next(f for f in after.risk_factors if f.key == "diabetes").present)

    def test_merge_rules(self):
        case = self.store.create_case(
            PatientProfile(name="Given", age=60), entry("note"),
            extraction([("diabetes", True, "type 2 diabetes"), ("smoking", True, None)],
                       name="Extracted", age=44, sex="male"), ml_tool.assess)
        factors = {f.key: f for f in case.risk_factors}
        self.assertEqual((case.profile.name, case.profile.age, case.profile.sex), ("Given", 60, "male"))
        self.assertTrue(factors["diabetes"].present)
        self.assertFalse(factors["smoking"].present)  # present without a quote is discarded

        stamp = factors["hypertension"].updated_at
        later = self.store.add_entry(
            case.case_id, entry("no diabetes now", EntryType.visit),
            extraction([("diabetes", False, "no diabetes now")]), ml_tool.assess)
        later_factors = {f.key: f for f in later.risk_factors}
        self.assertFalse(later_factors["diabetes"].present)  # explicit negation overwrites
        self.assertEqual(later_factors["diabetes"].quote, "no diabetes now")
        self.assertEqual(later_factors["hypertension"].updated_at, stamp)  # untouched factor keeps its stamp
        self.assertEqual([e.type for e in later.entries], [EntryType.intake, EntryType.visit])
        self.assertEqual(self.count("risk_assessments"), 2)  # history is kept; the latest is shown

    def test_conflicting_information_resolves_to_the_latest_timestamp(self):
        morning = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
        case = self.store.create_case(
            PatientProfile(name="Given"), entry("smoker", created_at=morning),
            extraction([("smoking", True, "smoker")]), ml_tool.assess)
        # A referral note recorded an hour before the intake, uploaded afterwards: the intake's
        # later timestamp keeps its information.
        earlier = self.store.add_entry(
            case.case_id, entry("quit smoking", EntryType.visit, created_at=morning - timedelta(hours=1)),
            extraction([("smoking", False, "quit smoking")]), ml_tool.assess)
        smoking = {f.key: f for f in earlier.risk_factors}["smoking"]
        self.assertTrue(smoking.present)
        self.assertEqual(smoking.quote, "smoker")
        self.assertEqual(smoking.updated_at, morning)
        # A note recorded after the intake wins: the latest timestamp takes priority.
        later = self.store.add_entry(
            case.case_id, entry("quit smoking", EntryType.visit, created_at=morning + timedelta(hours=1)),
            extraction([("smoking", False, "quit smoking")]), ml_tool.assess)
        smoking = {f.key: f for f in later.risk_factors}["smoking"]
        self.assertFalse(smoking.present)
        self.assertEqual(smoking.updated_at, morning + timedelta(hours=1))

    def test_the_intakes_information_is_stamped_at_the_triage_time(self):
        sheet = TriageAssessmentInput(assessed_at=datetime(2026, 12, 11, 14, 5, tzinfo=timezone.utc),
                                      complaint="chest pain")
        case = self.store.create_case(
            PatientProfile(name="Given"), entry("smoker"),  # recorded at the wall clock, not the sheet's time
            extraction([("smoking", True, "smoker")]), ml_tool.assess, triage=sheet)
        smoking = {f.key: f for f in case.risk_factors}["smoking"]
        self.assertEqual(smoking.updated_at, sheet.assessed_at)
        # A note timestamped before the sheet does not overwrite it; one at the sheet's moment does.
        before = self.store.add_entry(
            case.case_id, entry("quit smoking", EntryType.visit, created_at=sheet.assessed_at - timedelta(hours=1)),
            extraction([("smoking", False, "quit smoking")]), ml_tool.assess)
        self.assertTrue({f.key: f for f in before.risk_factors}["smoking"].present)
        same_moment = self.store.add_entry(
            case.case_id, entry("quit smoking", EntryType.visit, created_at=sheet.assessed_at),
            extraction([("smoking", False, "quit smoking")]), ml_tool.assess)
        self.assertFalse({f.key: f for f in same_moment.risk_factors}["smoking"].present)

    def test_implausible_extracted_values_are_ignored_not_fatal(self):
        case = self.store.create_case(PatientProfile(), entry("x"),
                                      extraction(age=250, language="english", name="   "), ml_tool.assess)
        self.assertIsNone(case.profile.age)
        self.assertIsNone(case.profile.name)
        self.assertIsNone(case.entries[0].language)

    def test_unknown_case(self):
        self.assertIsNone(self.store.get("0" * 32))
        with self.assertRaises(CaseNotFound):
            self.store.add_entry("0" * 32, entry("x", EntryType.visit), extraction(), ml_tool.assess)
        self.assertEqual(self.count("entries"), 0)

    def test_concurrent_writers_do_not_lose_or_corrupt_data(self):
        case = self.make()
        errors = []

        def worker(i):
            try:
                self.store.add_entry(case.case_id, entry(f"visit {i}", EntryType.visit), extraction(), ml_tool.assess)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(len(self.store.get(case.case_id).entries), 17)
        db.check_integrity(self.path)


class SearchTests(DatabaseCase):
    def test_list_search_and_paging(self):
        for i in range(7):
            self.make(f"complaint number {i}", name=f"Patient {i}")
        self.make("100% sure it is_the heart", name="Special")
        items, total = self.store.list_patients(None, limit=5, offset=0)
        self.assertEqual((len(items), total), (5, 8))
        page2, _ = self.store.list_patients(None, limit=5, offset=5)
        self.assertEqual(len(page2), 3)
        self.assertEqual(len({i.case_id for i in items + page2}), 8)
        self.assertEqual(self.store.list_patients("Patient 3")[1], 1)
        self.assertEqual(self.store.list_patients("PATIENT")[1], 7)  # case-insensitive
        self.assertEqual(self.store.list_patients("complaint number 2")[1], 1)  # matches the intake note
        self.assertEqual(self.store.list_patients("100%")[1], 1)  # LIKE wildcards are escaped
        self.assertEqual(self.store.list_patients("%")[1], 1)
        self.assertEqual(self.store.list_patients("_")[1], 1)
        self.assertEqual(self.store.list_patients("no such patient")[1], 0)
        self.assertEqual(self.store.list_patients("x' OR 1=1 --")[1], 0)  # parameterised, not interpolated
        self.assertEqual([r.model for r in items[0].risks], ["mock"])  # no trained model has scored them

    def test_most_recently_active_patient_comes_first(self):
        old, new = self.make(name="Old"), self.make(name="New")
        self.store.add_entry(old.case_id, entry("again", EntryType.visit), extraction(), ml_tool.assess)
        self.assertEqual(self.store.list_patients()[0][0].name, "Old")

    def test_sorting_by_name_and_risk(self):
        high, low = self.make(name="Carol"), self.make(name="albert")
        conn = db.connect(self.path)
        try:
            # A bare patient with no assessment or prediction: last in the risk order.
            conn.execute(
                "INSERT INTO patients (id, source, source_ref, name, age, sex, hospital_num, "
                "created_at, updated_at) VALUES (?, 'app', NULL, NULL, 60, 'male', 1, "
                "'2024-01-01T00:00:00', '2024-01-01T00:00:00')",
                ("bare" * 8,),
            )
            for case, probability in ((high, 0.9), (low, 0.1)):
                conn.execute(
                    "INSERT INTO model_predictions (patient_id, model, cutoff_hours, probability, "
                    "baseline, group_drivers, top_features, artifact_sha256, computed_at) "
                    "VALUES (?, 'embedding', 6.0, ?, 0.2, '{}', '[]', ?, 't')",
                    (case.case_id, probability, "x" * 64),
                )
            conn.commit()
        finally:
            conn.close()
        names = [i.name for i in self.store.list_patients(sort="name")[0]]
        self.assertEqual(names[:2], ["albert", "Carol"])  # alphabetical, case-insensitive
        self.assertIsNone(names[-1])  # the unnamed patient sorts last
        ranked = [i.name for i in self.store.list_patients(sort="risk")[0]]
        self.assertEqual(ranked, ["Carol", "albert", None])  # the primary model's scores decide


class SimulationClockTests(DatabaseCase):
    """The cohort's shared clock and the time-aware patient list (GET /patients?as_of)."""

    def entry_at(self, moment, content="chest pain", type_=EntryType.intake):
        return Entry(entry_id=uuid.uuid4().hex, type=type_, title="t", content=content, created_at=moment)

    def triaged(self, at, name=None, **profile):
        """A patient whose recorded triage time (the assessment's assessed_at) is their presentation time."""
        assessment = TriageAssessmentInput(assessed_at=at, complaint="chest pain",
                                           medical_history=[], medications=[], additional_findings=[])
        profile = {"name": name, **profile}
        return self.store.create_case(PatientProfile(**profile), self.entry_at(at), extraction(),
                                      ml_tool.assess, triage=assessment)

    def test_later_documented_history_maps_into_the_comorbidity_record(self):
        """History arriving on a later note (the H&P after triage) must reach the model's vocabulary even
        though the patient already presented: chronic conditions belong to the patient whenever documented."""
        day = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)
        case = self.triaged(day, name="H&P patient")
        later = TriageAssessmentInput(assessed_at=day + timedelta(hours=1),
                                      medical_history=["Type 2 diabetes mellitus"])
        categories = TriageCategories(admission_reasons=[], comorbidities=["Diabetes"], mapped_by="cohere")
        self.store.add_entry(case.case_id, self.entry_at(day + timedelta(hours=1), type_=EntryType.visit),
                             extraction(), ml_tool.assess, triage=later, categories=categories)
        with self.store._conn() as conn:
            comorbidities = {row[0] for row in conn.execute(
                "SELECT comorbidity FROM comorbidities WHERE patient_id=?", (case.case_id,))}
            reasons = {row[0] for row in conn.execute(
                "SELECT admission_reason FROM admission_reasons WHERE patient_id=?", (case.case_id,))}
        self.assertEqual(comorbidities, {"Diabetes"})
        self.assertIn("Chest discomfort", reasons)  # from the initial triage, not the reassessment
        self.assertEqual(reasons, {"Chest discomfort"})  # the later form's complaint adds nothing

    def rows(self, patient_id, model="embedding", probability=0.3, hours=(0.0, 6.0)):
        at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        return [(patient_id, model, h, probability, 0.05, {"ECG": 20.0}, [("ecg__x", 20.0)],
                 "a" * 64, at) for h in hours]

    def save(self, rows):
        with self.store.bulk_write() as conn:
            self.store.save_predictions(conn, rows)

    def names(self, as_of=None):
        items, total = self.store.list_patients(as_of=as_of)
        return [item.name for item in items], total

    def test_the_clock_is_unknown_without_patients(self):
        clock = self.store.simulation_clock()
        self.assertIsNone(clock.starts_at)
        self.assertIsNone(clock.ends_at)
        self.assertEqual(clock.admissions, [])

    def test_the_clock_reports_overlapping_admissions_in_latest_first_order(self):
        start = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)
        earlier = self.triaged(start)
        later = self.triaged(start + timedelta(hours=2))
        self.make()  # an untimed chart contributes to bounds only
        windows = self.store.simulation_clock().admissions
        self.assertEqual([window.case_id for window in windows], [later.case_id, earlier.case_id])
        self.assertEqual(
            [(window.starts_at, window.ends_at) for window in windows],
            [(start + timedelta(hours=2), start + timedelta(hours=8)), (start, start + timedelta(hours=6))],
        )

    def test_the_clock_spans_the_scored_window_and_app_charts(self):
        day = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)
        self.triaged(day, name="Early")
        clock = self.store.simulation_clock()
        self.assertEqual((clock.starts_at, clock.ends_at), (day, day + timedelta(hours=6)))
        late = self.make(name="Late")  # an app-created chart joins the clock at its creation time
        created = self.store.get(late.case_id).entered_at
        clock = self.store.simulation_clock()
        self.assertEqual(clock.starts_at, day)
        # The clock keeps SQLite's millisecond ("subsec") precision; created_at carries microseconds.
        self.assertGreaterEqual(clock.ends_at, created - timedelta(milliseconds=1))

    def test_a_recorded_note_time_extends_the_clock(self):
        day = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)
        case = self.triaged(day, name="Early")
        later = day + timedelta(hours=12)
        self.store.add_entry(case.case_id, self.entry_at(later, "re-assessed", EntryType.visit),
                             extraction(), ml_tool.assess,
                             triage=TriageAssessmentInput(assessed_at=later, medical_history=[],
                                                          medications=[], additional_findings=[]))
        self.assertEqual(self.store.simulation_clock().ends_at, later)

    def test_patients_enter_the_list_at_their_own_triage_time(self):
        eight, ten = (datetime(2026, 12, 8, h, 0, tzinfo=timezone.utc) for h in (8, 10))
        self.triaged(eight, name="Early")
        self.triaged(ten, name="Late")
        for as_at, expected in ((eight - timedelta(minutes=1), []),
                                (eight, ["Early"]),
                                (ten - timedelta(minutes=1), ["Early"]),
                                (ten, ["Late", "Early"])):  # newest entry first
            with self.subTest(as_of=as_at):
                self.assertEqual(self.names(as_at), (expected, len(expected)))

    def test_scores_are_each_patients_latest_saved_at_the_shared_time(self):
        at = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)
        case = self.triaged(at, name="Early")
        self.save(self.rows(case.case_id, probability=0.2, hours=(0.0,))
                  + self.rows(case.case_id, probability=0.6, hours=(2.0,))
                  + self.rows(case.case_id, probability=0.9, hours=(6.0,)))
        for as_at, score in ((at + timedelta(hours=1), 0.2),   # only the triage-hour score is saved by then
                            (at + timedelta(hours=2), 0.6),   # the 2-hour cutoff is the latest reached
                            (at + timedelta(hours=6), 0.9),
                            (at + timedelta(hours=9), 0.9)):  # past the last cutoff: the last saved one
            with self.subTest(as_of=as_at):
                (item,), total = self.store.list_patients(as_of=as_at)
                self.assertEqual([(r.model, r.score) for r in item.risks], [("embedding", score)])

    def test_the_list_ignores_the_clock_without_as_of(self):
        eight, ten = (datetime(2026, 12, 8, h, 0, tzinfo=timezone.utc) for h in (8, 10))
        self.triaged(ten, name="Late")
        self.triaged(eight, name="Early")
        self.assertEqual(self.names(), (["Early", "Late"], 2))  # most recently active first, as ever


    def test_patients_wait_until_their_scored_window_closes(self):
        at = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)
        self.triaged(at, name="Early")
        (item,), _ = self.store.list_patients(as_of=at + timedelta(hours=1))
        self.assertIs(item.waiting, True)   # inside the 6-hour scored window
        (item,), _ = self.store.list_patients(as_of=at + timedelta(hours=6))
        self.assertIs(item.waiting, False)  # the window has closed: a recorded patient
        chart = self.make(name="Chart")     # an app-created chart: no scored window, so never waiting
        entered = self.store.get(chart.case_id).entered_at
        # SQLite's unixepoch('subsec') rounds to the nearest millisecond, so a query at the chart's exact
        # sub-second creation time can sit a half-millisecond short of its rounded SQL entry time.
        items, _ = self.store.list_patients(as_of=entered + timedelta(milliseconds=1))
        self.assertEqual({i.name: i.waiting for i in items}, {"Early": False, "Chart": False})
        self.assertIsNone(self.store.list_patients()[0][0].waiting)  # no clock, no queue


class ImportTests(DatabaseCase):
    def dataset(self, root: Path) -> Path:
        root.mkdir()
        files = {
            "encounters": (["genc_id", "hospital_num", "age", "sex", "split"],
                           [[1, 2, 71, "M", "train"], [2, 3, 40, "F", "val"], [3, 1, 55, "M", "test"],
                            [4, 1, 999, "M", "train"], [5, 1, 60, "X", "train"], [6, 0, 60, "F", "train"]]),
            "comorbidities": (["genc_id", "condition"],
                              [[1, "diabetes"], [1, "dementia"], [1, "current_smoker"], [3, "hypertension"],
                               [3, "hypertension"], [99, "diabetes"]]),
            "admission_reasons": (["genc_id", "reason"], [[i, f"reason {i} -- workup"] for i in range(1, 7)]),
            "presenting_complaints": (["genc_id", "complaint_text"],
                                      [[i, f"complaint {i}."] for i in range(1, 7)]),
            "ecg": (["genc_id", "hours_from_admission", "finding"], [[1, 0.2, "ST elevation"], [2, -1, "bad time"]]),
            "vitals": (["genc_id", "hours_from_admission", "heart_rate", "systolic_bp", "diastolic_bp",
                        "oxygen_saturation", "respiratory_rate", "temperature_c"],
                       [[1, 0.0, 90, 140, 80, 97, 18, 36.5], [1, 1.0, 95, 150, 85, 140, 20, 36.8]]),
            "labs": (["genc_id", "lab_name", "hours_from_admission", "value"],
                     [[1, "troponin_i_ng_l", 0.5, 85.2], [1, "troponin_i_ng_l", 2.0, "n/a"], [77, "x", 1, 1]]),
            "imaging_orders": (["genc_id", "hours_from_admission", "order"], [[1, 1.5, "chest_xray"]]),
        }
        for name, (header, rows) in files.items():
            with (root / f"{name}.csv").open("w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(header)
                writer.writerows(rows)
        return root

    def test_import_validates_maps_and_is_idempotent(self):
        directory = self.dataset(Path(self.tmp.name) / "synth_cohort")
        report = importer.import_dataset(self.store, directory)
        self.assertEqual(report.imported, 3)
        self.assertEqual(len(report.rejected), 3)  # age 999, sex X, hospital 0
        self.assertEqual(dict(report.dropped_rows), {"comorbidities": 1, "ecg": 1, "vitals": 1, "labs": 2})
        self.assertEqual(self.count("patients"), 3)
        # vitals: 5 types at t=0 (SpO2 is not a raw vital); labs 1 (the "n/a" value was dropped); comorbidities
        # keep only diabetes and dementia (smoker and hypertension have no raw equivalent)
        self.assertEqual((self.count("vitals"), self.count("labs"), self.count("ecg"), self.count("imaging"),
                          self.count("comorbidities"), self.count("admission_reasons")), (5, 1, 1, 1, 2, 0))
        self.assertEqual(report.unmapped["comorbidities", "current_smoker"], 1)
        self.assertEqual(report.unmapped["comorbidities", "hypertension"], 1)
        self.assertEqual(report.unmapped["admission_reasons", "reason 1 -- workup"], 1)

        again = importer.import_dataset(self.store, directory)
        self.assertEqual((again.imported, again.already_present), (0, 3))
        self.assertEqual(self.count("patients"), 3)

        items, _ = self.store.list_patients("Synthetic patient 1")
        case = self.store.get(items[0].case_id)
        self.assertEqual((case.profile.age, case.profile.sex, items[0].source_ref), (71, "male", "1"))
        factors = {f.key: f for f in case.risk_factors}
        note = case.entries[0].content
        self.assertTrue(factors["diabetes"].present and factors["smoking"].present and factors["age_over_65"].present)
        self.assertFalse(factors["hypertension"].present)
        self.assertIsNotNone(factors["hypertension"].quote)  # explicit absence is evidenced by the record
        self.assertIsNone(factors["obesity"].quote)  # not recorded stays unknown
        for factor in case.risk_factors:
            if factor.quote:
                self.assertIn(factor.quote, note)  # every quote is verbatim from the note
        self.assertEqual(case.risk.model, "mock")
        self.assertEqual(self.store.list_patients("reason 1")[0][0].summary, "reason 1 -- workup")

    def test_limit_and_split_filters(self):
        directory = self.dataset(Path(self.tmp.name) / "synth_cohort")
        self.assertEqual(importer.import_dataset(self.store, directory, limit=1).imported, 1)
        self.assertEqual(importer.import_dataset(self.store, directory, splits={"test"}).imported, 1)

    def test_failed_import_changes_nothing(self):
        directory = self.dataset(Path(self.tmp.name) / "synth_cohort")
        calls = []

        def flaky(case):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("scorer died")
            return ml_tool.assess(case)

        with self.assertRaises(RuntimeError):
            importer.import_dataset(self.store, directory, assess=flaky)
        self.assertEqual(self.count("patients"), 0)

    def test_missing_files_are_reported(self):
        with self.assertRaises(FileNotFoundError):
            importer.import_dataset(self.store, Path(self.tmp.name))


class ApiTests(DatabaseCase):
    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient
        from app import main
        self.main = main
        patch = mock.patch.object(main, "store", self.store)
        patch.start()
        self.addCleanup(patch.stop)
        extract = mock.patch.object(main.agent, "extract",
                                    side_effect=lambda note: extraction([("smoking", True, "smoker")], age=61))
        extract.start()
        self.addCleanup(extract.stop)
        self.client = TestClient(main.app)

    def test_full_flow(self):
        self.assertEqual(self.client.get("/health").json(), {"ok": True})
        created = self.client.post("/cases", json={"name": "Ada", "intake_note": "61 y/o smoker"})
        self.assertEqual(created.status_code, 200, created.text)
        case_id = created.json()["case_id"]
        self.assertEqual(created.json()["profile"]["age"], 61)

        listing = self.client.get("/patients", params={"q": "ada"}).json()
        self.assertEqual((listing["total"], listing["items"][0]["case_id"]), (1, case_id))

        added = self.client.post(f"/cases/{case_id}/entries",
                                 json={"type": "visit", "title": "Follow-up", "content": "still a smoker"})
        self.assertEqual(len(added.json()["entries"]), 2)
        self.assertEqual(self.client.get(f"/cases/{case_id}").json(), added.json())
        self.assertEqual(self.client.get(f"/cases/{case_id}/risk").status_code, 200)

    def test_errors(self):
        self.assertEqual(self.client.get("/cases/" + "0" * 32).status_code, 404)
        self.assertEqual(self.client.post("/cases/" + "0" * 32 + "/entries",
                                          json={"type": "visit", "title": "t", "content": "c"}).status_code, 404)
        self.assertEqual(self.client.post("/cases", json={"age": 200, "intake_note": "x"}).status_code, 422)
        self.assertEqual(self.client.get("/patients", params={"limit": 0}).status_code, 422)
        self.assertEqual(self.client.get("/patients", params={"limit": 500}).status_code, 422)
        self.assertEqual(self.client.get("/patients", params={"offset": -1}).status_code, 422)

    def test_cohere_failure_leaves_no_patient_behind(self):
        with mock.patch.object(self.main.agent, "extract", side_effect=RuntimeError("cohere down")):
            with self.assertRaises(RuntimeError):
                self.client.post("/cases", json={"intake_note": "x"})
        self.assertEqual(self.count("patients"), 0)


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------------------------------------------
# Model input, stored predictions, displayed risk, evaluation
# ---------------------------------------------------------------------------------------------------------------
import json  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

from app import evaluation, model_input, predictions  # noqa: E402

MODEL_DIR = Path(__file__).resolve().parent.parent / "model" / "models" / "embedding"


class ModelInputTests(DatabaseCase):
    def imported(self):
        directory = ImportTests.dataset(self, Path(self.tmp.name) / "synth_cohort")
        importer.import_dataset(self.store, directory)
        out = Path(self.tmp.name) / "tables"
        with self.store._conn() as conn:
            report = model_input.export_tables(conn, "synth_cohort", out)
        return report, out

    def read(self, out, name):
        with (out / f"{name}.csv").open(newline="", encoding="utf-8") as f:  # export_tables writes UTF-8
            return list(csv.DictReader(f))

    def test_export_is_a_plain_dump_in_the_models_shape(self):
        report, out = self.imported()
        self.assertEqual(report.patients, 3)
        for name, header in model_input.HEADERS.items():
            with (out / f"{name}.csv").open() as f:
                self.assertEqual(next(csv.reader(f)), header)
        enc = {r["encounter_num"]: r for r in self.read(out, "encounters")}
        self.assertEqual((enc["1"]["sex"], enc["1"]["age"], enc["1"]["hospital_num"], enc["1"]["income_quintile"]),
                         ("M", "71", str(config.HOSPITAL_NUM), "NA"))
        self.assertEqual(enc["1"]["presentation_time"], "2024-01-01T08:00:00Z")
        self.assertEqual({r["comorbidity"] for r in self.read(out, "comorbidities") if r["encounter_num"] == "1"},
                         {"Diabetes", "Dementia"})
        ecg = self.read(out, "ecg")[0]
        self.assertEqual((ecg["st_segment"], ecg["rhythm"], ecg["t_wave"]), ("Elevation", "", ""))  # only what it states
        vitals = self.read(out, "vitals")
        self.assertEqual({r["vital_type"] for r in vitals}, {"hr", "sbp", "dbp", "respiratory_rate", "temperature"})
        self.assertEqual({r["unit"] for r in vitals if r["vital_type"] == "temperature"}, {"°C"})
        lab = self.read(out, "labs")[0]
        self.assertEqual((lab["test_name"], lab["unit"], lab["collection_time"] == lab["result_available_time"]),
                         ("High-sensitivity troponin I", "ng/L", True))
        self.assertEqual(self.read(out, "imaging")[0]["modality"], "X-ray")

    def test_the_raw_vocabularies_are_exactly_the_trained_models_vocabulary(self):
        manifest_path = MODEL_DIR / "manifest.json"
        if not manifest_path.exists():
            self.skipTest("model artifacts not imported")
        vocab = json.loads(manifest_path.read_text())["vocab"]
        self.assertEqual(set(hdn_schema.COMORBIDITIES), set(vocab["comorb"]))
        self.assertEqual(set(hdn_schema.ADMISSION_REASONS), set(vocab["reason"]))
        self.assertEqual(set(hdn_schema.IMAGING_MODALITIES), set(vocab["imaging"]))
        self.assertEqual({t.lower() for t in hdn_schema.LAB_UNITS}, set(vocab["labs"]))
        for column, values in hdn_schema.ECG_VALUES.items():
            self.assertEqual(set(values), set(vocab["ecg"][column]), column)

    def test_database_enforces_the_vocabulary_frozen_in_the_migration(self):
        """Every vocabulary value is accepted and a value outside it is rejected, so the frozen SQL lists and
        hdn_schema cannot drift apart unnoticed."""
        case = self.make()
        pid, t = case.case_id, "2024-01-01T08:00:00Z"
        conn = db.connect(self.path)
        ok = lambda sql, *args: conn.execute(sql, (pid, *args))
        try:
            for c in hdn_schema.COMORBIDITIES:
                ok("INSERT INTO comorbidities VALUES (?, ?)", c)
            for r in hdn_schema.ADMISSION_REASONS:
                ok("INSERT INTO admission_reasons VALUES (?, ?)", r)
            for column, values in hdn_schema.ECG_VALUES.items():
                for v in values:
                    ok(f"INSERT INTO ecg (patient_id, performed_date_time, {column}) VALUES (?, ?, ?)", t, v)
            for m in hdn_schema.IMAGING_MODALITIES:
                ok("INSERT INTO imaging (patient_id, order_id, modality, order_time) VALUES (?, ?, ?, ?)", f"o-{m}", m, t)
            for n, (test, unit) in enumerate(hdn_schema.LAB_UNITS.items()):
                ok("INSERT INTO labs (patient_id, lab_id, test_name, value, unit, collection_time, "
                   "result_available_time) VALUES (?, ?, ?, 1, ?, ?, ?)", f"l{n}", test, unit, t, t)
            for vital, unit in hdn_schema.VITAL_UNITS.items():
                ok("INSERT INTO vitals (patient_id, measurement_time, vital_type, value, unit) VALUES (?, ?, ?, 1, ?)",
                   t, vital, unit)
            bad = [
                ("INSERT INTO comorbidities VALUES (?, ?)", ("Hypertension",)),  # not in the model's vocabulary
                ("INSERT INTO admission_reasons VALUES (?, ?)", ("Syncope",)),
                ("INSERT INTO ecg (patient_id, performed_date_time, rhythm) VALUES (?, ?, ?)", (t, "Normal")),
                ("INSERT INTO ecg (patient_id, performed_date_time) VALUES (?, ?)", (t,)),  # a row that says nothing
                ("INSERT INTO ecg (patient_id, performed_date_time, rhythm) VALUES (?, ?, ?)", ("yesterday", "Normal sinus")),
                ("INSERT INTO vitals (patient_id, measurement_time, vital_type, value, unit) VALUES (?, ?, 'hr', 80, 'mmHg')", (t,)),
                ("INSERT INTO vitals (patient_id, measurement_time, vital_type, value, unit) VALUES (?, ?, 'pulse', 80, 'bpm')", (t,)),
                ("INSERT INTO vitals (patient_id, measurement_time, vital_type, value, unit) VALUES (?, ?, 'hr', -1, 'bpm')", (t,)),
                ("INSERT INTO labs (patient_id, lab_id, test_name, value, unit, collection_time, result_available_time) "
                 "VALUES (?, 'x', 'creatinine', 1, 'mg/dL', ?, ?)", (t, t)),  # right test, wrong unit
                ("INSERT INTO labs (patient_id, lab_id, test_name, value, unit, collection_time, result_available_time) "
                 "VALUES (?, 'y', 'creatinine', 1, 'umol/L', '2024-01-01T09:00:00Z', ?)", (t,)),  # result before collection
                ("INSERT INTO imaging (patient_id, order_id, modality, order_time) VALUES (?, 'z', 'PET', ?)", (t,)),
            ]
            for sql, args in bad:
                with self.subTest(sql=sql[:60], args=args), self.assertRaises(sqlite3.IntegrityError):
                    ok(sql, *args)
        finally:
            conn.close()

    def test_raw_record_validation_names_what_is_outside_the_schema(self):
        good = hdn_schema.RawRecord(presentation_time="2024-01-01T08:00:00Z", comorbidities=["Diabetes"],
                                    ecgs=[("2024-01-01T08:10:00Z", {"st_segment": "Elevation"})])
        good.validate()
        for bad in (hdn_schema.RawRecord(comorbidities=["Hypertension"]),
                    hdn_schema.RawRecord(ecgs=[("2024-01-01T08:10:00Z", {"st_segment": "Normal sinus"})]),
                    hdn_schema.RawRecord(vitals=[("2024-01-01T08:00:00Z", "hr", 80.0, "mmHg")]),
                    hdn_schema.RawRecord(income_quintile=6), hdn_schema.RawRecord(presentation_time="8am")):
            with self.assertRaises(ValueError):
                bad.validate()

    def test_gemmi_mapping_fills_only_what_the_source_states(self):
        dropped = Counter()
        raw = gemmi_mapping.to_raw(
            "7", conditions=["diabetes", "hypertension"], reason="presyncope",
            ecgs=[(0.5, "ST elevation")], vitals=[(0.0, 90.0, 140.0, 80.0, 97.0, 18.0, 36.5)],
            labs=[("troponin_i_ng_l", 1.0, 12.5), ("lactate", 1.0, 2.0)], imaging=[(2.0, "echo"), (1.0, "pet_scan")],
            dropped=dropped)
        self.assertEqual(raw.comorbidities, ["Diabetes"])
        self.assertEqual(raw.admission_reasons, ["Lightheadedness"])
        self.assertEqual(raw.ecgs, [("2024-01-01T08:30:00Z", {"st_segment": "Elevation"})])  # the other 5 stay unknown
        self.assertEqual([v[1] for v in raw.vitals], ["hr", "sbp", "dbp", "respiratory_rate", "temperature"])
        self.assertEqual(raw.labs, [("7-lab-1", "High-sensitivity troponin I", 12.5, "ng/L",
                                     "2024-01-01T09:00:00Z", "2024-01-01T09:00:00Z")])
        self.assertEqual(raw.imaging, [("7-img-1", "Echocardiography", "2024-01-01T10:00:00Z")])
        self.assertEqual(dropped, Counter({("comorbidities", "hypertension"): 1, ("labs", "lactate"): 1,
                                           ("imaging", "pet_scan"): 1}))
        self.assertIsNone(raw.income_quintile)

    def test_exported_tables_load_in_the_kit(self):
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "model" / "second_look"))
            import suite
        except ImportError:
            self.skipTest("kit dependencies not installed")
        _, out = self.imported()
        d = suite.load(out)
        self.assertEqual(sorted(d["ids"]), ["1", "2", "3"])
        self.assertEqual(set(d["labs"]["measure"].dropna()), {"high-sensitivity troponin i"})
        self.assertEqual(int(d["labs"]["value"].notna().sum()), 1)  # unit rules recognised, value kept
        self.assertEqual(int(d["vitals"]["value"].notna().sum()), 5)

    def test_deleting_a_patient_removes_their_raw_record_and_predictions(self):
        self.imported()
        (one,), _ = self.store.list_patients("Synthetic patient 1")
        other = self.store.list_patients("Synthetic patient 2")[0][0]
        at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with self.store.bulk_write() as conn:
            self.store.save_predictions(conn, [(p.case_id, "embedding", 6.0, .3, .05, {"ECG": 1.0}, [("x", 1.0)], "a" * 64, at)
                                               for p in (one, other)])
        tables = ("entries", "risk_factors", "risk_assessments", "comorbidities", "admission_reasons", "ecg", "vitals",
                  "labs", "imaging", "model_predictions")
        count = lambda pid: {t: self.count_where(t, pid) for t in tables}
        before = count(one.case_id)
        self.assertGreater(before["vitals"], 0)
        self.assertGreater(before["labs"], 0)
        self.assertTrue(self.store.delete_case(one.case_id))
        self.assertEqual(count(one.case_id), {t: 0 for t in tables})  # nothing about them is left behind
        self.assertEqual(count(other.case_id)["model_predictions"], 1)  # and nobody else is touched
        self.assertFalse(self.store.delete_case(one.case_id))  # already gone
        db.check_integrity(self.path)

    def count_where(self, table, patient_id):
        conn = db.connect(self.path)
        try:
            return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE patient_id = ?", (patient_id,)).fetchone()[0]
        finally:
            conn.close()

    def test_upgrading_a_v2_database_replaces_imported_patients_and_keeps_app_patients(self):
        old = str(Path(self.tmp.name) / "old.sqlite3")
        with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:2]):
            db.migrate(old)
        conn = db.connect(old)
        for pid, source, ref in (("a" * 32, "app", None), ("b" * 32, "gemmi", "5")):
            conn.execute("INSERT INTO patients (id, source, source_ref, created_at, updated_at) VALUES (?, ?, ?, 't', 't')",
                         (pid, source, ref))
            conn.execute("INSERT INTO entries (id, patient_id, type, title, content, created_at) "
                         "VALUES (?, ?, 'intake', 't', 'note', 't')", (pid, pid))
        conn.close()
        self.assertEqual(db.migrate(old), db.MIGRATIONS[-1][0])
        db.check_integrity(old)
        conn = db.connect(old)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT id FROM patients")], ["a" * 32])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM vitals").fetchone()[0], 0)
        finally:
            conn.close()


class PredictionStoreTests(DatabaseCase):
    def rows(self, patient_id, model="embedding", probability=0.3, hours=(0.0, 6.0)):
        at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        return [(patient_id, model, h, probability, 0.05, {"ECG": 20.0, "Vitals": 5.0}, [("ecg__x", 20.0)],
                 "a" * 64, at) for h in hours]

    def save(self, rows):
        with self.store.bulk_write() as conn:
            self.store.save_predictions(conn, rows)

    def test_save_replace_and_read_back(self):
        case = self.make()
        self.save(self.rows(case.case_id) + self.rows(case.case_id, model="embedding-narrow", probability=0.1))
        self.save(self.rows(case.case_id, probability=0.4))  # recomputing replaces, never duplicates
        stored = self.store.get_predictions(case.case_id)
        self.assertEqual([(p.model, p.cutoff_hours, p.probability) for p in stored],
                         [("embedding", 0.0, 0.4), ("embedding", 6.0, 0.4),
                          ("embedding-narrow", 0.0, 0.1), ("embedding-narrow", 6.0, 0.1)])
        self.assertEqual(stored[0].group_drivers, {"ECG": 20.0, "Vitals": 5.0})
        self.assertEqual(stored[0].top_features, [("ecg__x", 20.0)])
        self.assertIsNone(self.store.get_predictions("0" * 32))

    def test_database_rejects_bad_predictions_and_stores_no_outcome(self):
        case = self.make()
        for bad in ({"probability": 1.5}, {"hours": (7.0,)}):
            with self.subTest(bad=bad), self.assertRaises(sqlite3.IntegrityError):
                self.save(self.rows(case.case_id, **bad))
        self.assertEqual(self.count("model_predictions"), 0)  # the failed batch rolled back
        conn = db.connect(self.path)
        try:
            columns = {r[1] for t in ("patients", "model_predictions") for r in conn.execute(f"PRAGMA table_info({t})")}
        finally:
            conn.close()
        self.assertFalse({"label", "mi_6h", "outcome"} & columns)

    def test_primary_models_prediction_is_the_displayed_risk(self):
        case = self.make()
        self.assertEqual(self.store.get(case.case_id).risk.model, "mock")
        self.save(self.rows(case.case_id, model="embedding-narrow", probability=0.9))
        self.assertEqual(self.store.get(case.case_id).risk.model, "mock")  # only the primary model is used
        self.save(self.rows(case.case_id, hours=(0.0,)))
        self.assertEqual(self.store.get(case.case_id).risk.model, "mock")  # and only its full-window prediction
        self.save(self.rows(case.case_id, probability=0.3))
        risk = self.store.get(case.case_id).risk
        self.assertEqual((risk.model, risk.score, risk.ci_lower, risk.driver_unit),
                         ("embedding", 0.3, None, "probability_points"))
        self.assertEqual([d.feature for d in risk.drivers], ["ECG", "Vitals"])

    def test_every_trained_model_is_returned_side_by_side(self):
        case = self.make()
        self.assertEqual(self.store.get(case.case_id).model_risks, [])  # mock-only patients have none
        # stored in the "wrong" order and with a non-full-window row, which must not appear
        self.save(self.rows(case.case_id, model="embedding-narrow", probability=0.1)
                  + self.rows(case.case_id, model="embedding", probability=0.3)
                  + self.rows(case.case_id, model="some-other-model", probability=0.2, hours=(6.0,)))
        loaded = self.store.get(case.case_id)
        self.assertEqual([(r.model, r.score) for r in loaded.model_risks],
                         [("embedding", 0.3), ("embedding-narrow", 0.1), ("some-other-model", 0.2)])
        for risk in loaded.model_risks:
            self.assertEqual((risk.ci_lower, risk.driver_unit), (None, "probability_points"))
            self.assertEqual([d.feature for d in risk.drivers], ["ECG", "Vitals"])
        self.assertEqual((loaded.risk.model, loaded.risk.score), ("embedding", 0.3))  # `risk` stays the primary

    def test_the_picker_shows_the_same_risks_as_the_opened_case(self):
        case = self.make()
        self.assertEqual([(r.model) for r in self.store.list_patients()[0][0].risks], ["mock"])
        self.save(self.rows(case.case_id, probability=0.3)
                  + self.rows(case.case_id, model="embedding-narrow", probability=0.1))
        (item,), _ = self.store.list_patients()
        self.assertEqual([(r.model, r.score) for r in item.risks], [("embedding", 0.3), ("embedding-narrow", 0.1)])
        self.assertEqual([(r.model, r.score) for r in self.store.get(case.case_id).model_risks],
                         [(r.model, r.score) for r in item.risks])

    def test_a_patient_with_only_the_narrow_model_still_lists_and_orders_correctly(self):
        a, b = self.make(name="A"), self.make(name="B")
        self.save(self.rows(a.case_id, model="embedding-narrow", probability=0.1))
        self.save(self.rows(b.case_id, probability=0.3) + self.rows(b.case_id, model="embedding-narrow", probability=0.2))
        by_name = {i.name: [r.model for r in i.risks] for i in self.store.list_patients()[0]}
        self.assertEqual(by_name, {"A": ["embedding-narrow"], "B": ["embedding", "embedding-narrow"]})

    def test_new_notes_do_not_replace_a_trained_models_risk(self):
        case = self.make()
        self.save(self.rows(case.case_id))
        before = self.count("risk_assessments")
        updated = self.store.add_entry(case.case_id, entry("more", EntryType.visit), extraction(), ml_tool.assess)
        self.assertEqual(updated.risk.model, "embedding")
        self.assertEqual(self.count("risk_assessments"), before)  # no hidden mock assessment piles up
        self.assertEqual(len(updated.entries), 2)

    def test_read_outputs_parses_the_runners_files_and_rejects_incomplete_ones(self):
        out = Path(self.tmp.name) / "run"
        out.mkdir()
        header = ["encounter_num", "predicted_probability", "baseline_probability", "driver_pp__ECG",
                  "driver_pp__Vitals", "top_feature_drivers", "top_group_drivers"]
        def write(rows):
            with (out / "6h_drivers.csv").open("w", newline="") as f:
                w = csv.writer(f); w.writerow(header); w.writerows(rows)
        write([["e1", .35, .05, .2, .1, "ecg__st_segment=Elevation +20.00pp; lab__high-sensitivity troponin i__max -1.50pp",
                "ECG +20.00pp"]])
        at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        (row,) = predictions.read_outputs("embedding", out, [6.0], {"e1": "p" * 32}, "f" * 64, at)
        self.assertEqual(row[:5], ("p" * 32, "embedding", 6.0, 0.35, 0.05))
        self.assertEqual(row[5], {"ECG": 20.0, "Vitals": 10.0})
        self.assertEqual(row[6], [("ecg__st_segment=Elevation", 20.0), ("lab__high-sensitivity troponin i__max", -1.5)])
        with self.assertRaises(ValueError):  # an exported encounter with no prediction
            predictions.read_outputs("embedding", out, [6.0], {"e1": "p" * 32, "e2": "q" * 32}, "f" * 64, at)
        with self.assertRaises(ValueError):  # a prediction for an encounter that was never exported
            predictions.read_outputs("embedding", out, [6.0], {"zz": "p" * 32}, "f" * 64, at)

    def test_api_exposes_predictions(self):
        from fastapi.testclient import TestClient
        from app import main
        case = self.make()
        self.save(self.rows(case.case_id))
        with mock.patch.object(main, "store", self.store):
            client = TestClient(main.app)
            body = client.get(f"/cases/{case.case_id}/predictions").json()
            self.assertEqual(len(body), 2)
            self.assertEqual(body[0]["group_drivers"], {"ECG": 20.0, "Vitals": 5.0})
            self.assertEqual(client.get("/cases/" + "0" * 32 + "/predictions").status_code, 404)
            self.assertEqual(client.get(f"/cases/{case.case_id}").json()["risk"]["model"], "embedding")
            self.save(self.rows(case.case_id, model="embedding-narrow", probability=0.1))
            body = client.get(f"/cases/{case.case_id}").json()
            self.assertEqual([r["model"] for r in body["model_risks"]], ["embedding", "embedding-narrow"])
            listing = client.get("/patients").json()["items"][0]
            self.assertEqual([r["model"] for r in listing["risks"]], ["embedding", "embedding-narrow"])


class EvaluationTests(unittest.TestCase):
    def test_metrics_and_the_always_negative_baseline(self):
        y = [1, 1, 0, 0, 0, 0, 0, 0, 0, 0]
        p = [.9, .4, .6, .1, .1, .1, .1, .1, .1, .1]
        r = evaluation.evaluate(y, p)
        self.assertEqual((r["n"], r["mi_cases"], r["accuracy_if_nobody_flagged"]), (10, 2, 0.8))
        at = r["at_threshold_0.5"]  # flags the .9 (a hit) and the .6 (a false alarm)
        self.assertEqual((at["mi_found"], at["false_alarms"], at["mi_missed"], at["accuracy"]), (1, 1, 1, 0.8))
        top = r["at_top_10pct"]  # capacity 1 patient: the .9
        self.assertEqual((top["flagged"], top["mi_found"], top["accuracy"]), (1, 1, 0.9))
        self.assertAlmostEqual(r["auroc"], 15 / 16)

    def test_labels_come_from_files_and_bad_ones_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "labels_train.csv").write_text("genc_id,mi_6h\n1,0\n2,1\n")
            Path(tmp, "labels_val.csv").write_text("genc_id,mi_6h\n3,1\n")
            self.assertEqual(evaluation.read_labels(tmp), {"1": 0, "2": 1, "3": 1})
            Path(tmp, "labels_val.csv").write_text("genc_id,mi_6h\n2,1\n")  # duplicate of a train label
            with self.assertRaises(ValueError):
                evaluation.read_labels(tmp)
            with self.assertRaises(FileNotFoundError):
                evaluation.read_labels(tmp + "/missing")


class ContextCacheTests(DatabaseCase):
    """Guideline context and next steps persist in SQLite, keyed by the inputs that produced them."""

    def test_generated_context_is_stored_and_reused_until_its_inputs_change(self):
        from app.optional_context import persisted_context
        from app.schemas import Guidance

        case = self.make()
        calls = []

        def generate(text):
            def run():
                calls.append(text)
                return Guidance(narrative=text, citations=[], model="real-model")
            return run

        first = persisted_context(self.store, case.case_id, "guidance-test", [uuid.uuid4().hex], Guidance, generate("a"))
        identity = [uuid.uuid4().hex]
        persisted_context(self.store, case.case_id, "guidance-test", identity, Guidance, generate("b"))
        # A fresh process (empty memory cache) reads the stored row instead of generating.
        with mock.patch("app.optional_context._cached", {}):
            again = persisted_context(self.store, case.case_id, "guidance-test", identity, Guidance, generate("c"))
        self.assertEqual(first.narrative, "a")
        self.assertEqual(again.narrative, "b")
        self.assertEqual(calls, ["a", "b"])
        self.assertEqual(self.count("context_cache"), 1)  # one row per patient and namespace

        self.store.delete_case(case.case_id)
        self.assertEqual(self.count("context_cache"), 0)

    def test_mock_output_is_not_stored(self):
        from app.optional_context import persisted_context
        from app.schemas import Guidance

        case = self.make()
        persisted_context(self.store, case.case_id, "guidance-test", [uuid.uuid4().hex], Guidance,
                          lambda: Guidance(narrative="x", citations=[], model="mock"))
        self.assertEqual(self.count("context_cache"), 0)
