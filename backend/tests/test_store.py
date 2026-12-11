"""Patient database tests: schema constraints, atomic writes, merge rules, import, search, concurrency, HTTP API.

Run from backend/:  python -m unittest discover -s tests -v
No network and no Cohere key needed: extraction is replaced with hand-built results.
"""
import csv
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# These tests are about the store, so they score with the fast manifest scorer rather than the trained model.
os.environ["SCORING_MODEL"] = "mock"

from app import db, importer, ml_tool  # noqa: E402
from app.case_store import CaseNotFound, CaseStore  # noqa: E402
from app.observations import BY_KEY as OBS_BY_KEY  # noqa: E402
from app.schemas import (  # noqa: E402
    CodedItem, EcgReading, Encounter, Entry, EntryType, ExtractedFactor, Extraction, Observation, PatientProfile,
    RISK_FACTOR_KEYS, RiskAssessment, TrajectoryPoint, utcnow,
)


def extraction(factors=(), **fields) -> Extraction:
    """Extraction with the given (key, present, quote) factors and every other key not mentioned."""
    given = {k: ExtractedFactor(key=k, present=p, value=k if p else None, quote=q) for k, p, q in factors}
    return Extraction(
        risk_factors=[given.get(k, ExtractedFactor(key=k, present=False)) for k in RISK_FACTOR_KEYS], **fields)


def entry(content="chest pain", type_=EntryType.intake, language=None) -> Entry:
    return Entry(entry_id=uuid.uuid4().hex, type=type_, title="t", content=content, language=language,
                 created_at=utcnow())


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

    def test_database_from_a_newer_app_is_refused(self):
        conn = db.connect(self.path)
        conn.execute("INSERT INTO schema_migrations VALUES (99, 'future', 'x', 'now')")
        conn.close()
        with self.assertRaises(db.SchemaError):
            db.migrate(self.path)

    def test_failed_migration_leaves_no_trace(self):
        latest = db.MIGRATIONS[-1][0]
        bad = [*db.MIGRATIONS, (latest + 1, "broken", "CREATE TABLE ok_table (x INTEGER);\nCREATE TABLE ok_table (x INTEGER);")]
        with mock.patch.object(db, "MIGRATIONS", bad):
            with self.assertRaises(sqlite3.OperationalError):
                db.migrate(self.path)
        conn = db.connect(self.path)
        try:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
            self.assertNotIn("ok_table", names)
            self.assertEqual(conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], latest)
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
        self.assertIsNotNone(items[0].risk_score)

    def test_most_recently_active_patient_comes_first(self):
        old, new = self.make(name="Old"), self.make(name="New")
        self.store.add_entry(old.case_id, entry("again", EntryType.visit), extraction(), ml_tool.assess)
        self.assertEqual(self.store.list_patients()[0][0].name, "Old")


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
        self.assertEqual((self.count("vitals"), self.count("lab_results"), self.count("ecg_findings"),
                          self.count("imaging_orders"), self.count("patient_conditions")), (1, 1, 1, 1, 4))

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


class ModelInputTests(ImportTests):
    """Reuses the mini dataset from ImportTests (its own tests are inherited and run again; they are cheap)."""

    def exported(self):
        directory = self.dataset(Path(self.tmp.name) / "synth_cohort")
        importer.import_dataset(self.store, directory)
        out = Path(self.tmp.name) / "tables"
        with self.store._conn() as conn:
            report = model_input.export_tables(conn, "synth_cohort", out)
        return report, out

    def read(self, out, name):
        with (out / f"{name}.csv").open(newline="") as f:
            return list(csv.DictReader(f))

    def test_tables_have_the_models_shape_and_drop_what_has_no_equivalent(self):
        report, out = self.exported()
        self.assertEqual(report.patients, 3)
        for name, header in model_input.HEADERS.items():
            self.assertEqual(list(self.read(out, name)[0].keys()) if self.read(out, name) else header, header)
        enc = {r["encounter_num"]: r for r in self.read(out, "encounters")}
        self.assertEqual((enc["1"]["sex"], enc["1"]["age"], enc["1"]["hospital_num"], enc["1"]["income_quintile"]),
                         ("M", "71", "2", ""))
        # diabetes and dementia exist in the model vocabulary; current_smoker does not
        self.assertEqual({r["comorbidity"] for r in self.read(out, "comorbidities") if r["encounter_num"] == "1"},
                         {"Diabetes", "Dementia"})
        self.assertEqual(report.dropped["comorbidities"], {"current_smoker": 1, "hypertension": 1})  # the duplicate row was merged on import
        self.assertEqual(self.read(out, "admission_reasons"), [])  # none of the mini dataset's reasons map
        ecg = self.read(out, "ecg")[0]
        self.assertEqual((ecg["st_segment"], ecg["rhythm"], ecg["t_wave"]), ("Elevation", "", ""))  # only what it states
        vitals = self.read(out, "vitals")
        self.assertEqual({r["vital_type"] for r in vitals}, {"hr", "sbp", "dbp", "respiratory_rate", "temperature"})
        self.assertEqual(self.read(out, "labs")[0]["test_name"], "High-sensitivity troponin I")
        self.assertEqual(self.read(out, "labs")[0]["collection_time"], self.read(out, "labs")[0]["result_available_time"])
        self.assertEqual(self.read(out, "imaging")[0]["modality"], "X-ray")

    def test_every_mapped_value_exists_in_the_trained_models_vocabulary(self):
        manifest_path = MODEL_DIR / "manifest.json"
        if not manifest_path.exists():
            self.skipTest("model artifacts not imported")
        vocab = json.loads(manifest_path.read_text())["vocab"]
        self.assertLessEqual(set(model_input.COMORBIDITY.values()), set(vocab["comorb"]))
        self.assertLessEqual(set(model_input.ADMISSION_REASON.values()), set(vocab["reason"]))
        self.assertLessEqual(set(model_input.IMAGING.values()), set(vocab["imaging"]))
        self.assertLessEqual({v[0].lower() for v in model_input.LAB.values()}, set(vocab["labs"]))
        for column, value in model_input.ECG.values():
            self.assertIn(value, vocab["ecg"][column])

    def test_exported_tables_load_in_the_kit(self):
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "model" / "second_look"))
            import suite
        except ImportError:
            self.skipTest("kit dependencies not installed")
        _, out = self.exported()
        d = suite.load(out)
        self.assertEqual(sorted(d["ids"]), ["1", "2", "3"])
        self.assertEqual(set(d["labs"]["measure"].dropna()), {"high-sensitivity troponin i"})
        self.assertEqual(int(d["labs"]["value"].notna().sum()), 1)  # unit rules recognised, value kept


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

    def test_the_picker_shows_the_same_risk_as_the_opened_case(self):
        case = self.make()
        self.assertEqual(self.store.list_patients()[0][0].risk_model, "mock")
        self.save(self.rows(case.case_id, probability=0.3))
        (item,), _ = self.store.list_patients()
        self.assertEqual((item.risk_model, item.risk_score), ("embedding", 0.3))
        self.assertEqual(self.store.get(case.case_id).risk.score, item.risk_score)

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


class EvidenceTests(PredictionStoreTests):
    """Note evidence for the live model: persisted, merged, and presented the same way for imported patients."""

    def obs(self, key, value, hours, quote, entry_id="e" * 32):
        spec = OBS_BY_KEY[key]
        return Observation(key=key, label=spec.label, group=spec.group, unit=spec.unit, value=value, quote=quote,
                           entry_id=entry_id, time_hours=hours, recorded_at=utcnow())

    def live_assess(self, score=0.8):
        def assess(case):
            return RiskAssessment(score=score, drivers=[], imputed_fields=[], model="bge-embeddings",
                                  assessed_at=utcnow(), trajectory=[TrajectoryPoint(hours=0, score=0.2)],
                                  driver_groups={"Troponin": 31.5})
        return assess

    def test_note_evidence_persists_and_merges_without_repeats(self):
        trop0 = self.obs("hs_troponin_i", 185.0, 0.0, "hs-TnI 185 ng/L")
        enc = Encounter(comorbidities=[CodedItem(value="Diabetes", quote="T2DM", entry_id="e" * 32)],
                        ecgs=[EcgReading(t_wave="Inverted", quote="TWI V4-V6", entry_id="e" * 32)])
        case = self.store.create_case(PatientProfile(), entry("note"), extraction(), ml_tool.assess, [trop0], enc)
        trop3 = self.obs("hs_troponin_i", 342.0, 3.0, "342 ng/L at 3 h")
        again = Encounter(comorbidities=[CodedItem(value="Diabetes", quote="diabetic", entry_id="f" * 32)],
                          ecgs=[EcgReading(t_wave="Inverted", quote="TWI V4-V6", entry_id="f" * 32)])
        self.store.add_entry(case.case_id, entry("more", EntryType.lab), extraction(), ml_tool.assess,
                             [trop0, trop3], again)
        stored = self.store.get(case.case_id)
        self.assertEqual([(o.value, o.time_hours) for o in stored.observations], [(185.0, 0.0), (342.0, 3.0)])
        self.assertEqual([c.value for c in stored.encounter.comorbidities], ["Diabetes"])
        self.assertEqual(len(stored.encounter.ecgs), 1)

    def test_a_failed_assessment_stores_no_evidence(self):
        def broken(case):
            raise RuntimeError("scorer down")
        with self.assertRaises(RuntimeError):
            self.store.create_case(PatientProfile(), entry("note"), extraction(), broken,
                                   [self.obs("heart_rate", 88.0, 0.0, "HR 88")])
        self.assertEqual((self.count("patients"), self.count("case_evidence")), (0, 0))

    def test_live_assessment_keeps_its_detail_and_outranks_the_precomputed_one(self):
        case = self.make()
        self.save(self.rows(case.case_id))
        self.assertEqual(self.store.get(case.case_id).risk.model, "embedding")
        updated = self.store.add_entry(case.case_id, entry("trop 342", EntryType.lab), extraction(),
                                       self.live_assess(), live_model=True)
        self.assertEqual((updated.risk.model, updated.risk.score), ("bge-embeddings", 0.8))
        self.assertEqual(updated.risk.driver_groups, {"Troponin": 31.5})
        self.assertEqual([p.score for p in updated.risk.trajectory], [0.2])
        (item,), _ = self.store.list_patients()
        self.assertEqual(item.risk_score, 0.8)  # the picker and the opened case agree

    def test_imported_record_is_presented_as_evidence(self):
        directory = ImportTests.dataset(self, Path(self.tmp.name) / "synth_cohort")
        importer.import_dataset(self.store, directory)
        items, _ = self.store.list_patients("Synthetic patient 1")
        case = self.store.get(items[0].case_id)
        values = {(o.key, o.time_hours): o.value for o in case.observations}
        self.assertEqual(values[("hs_troponin_i", 0.5)], 85.2)
        self.assertEqual(values[("heart_rate", 0.0)], 90.0)
        self.assertEqual(values[("spo2", 0.0)], 97.0)
        self.assertEqual([(e.st_segment, e.t_wave, e.time_hours) for e in case.encounter.ecgs],
                         [("Elevation", None, 0.2)])
        self.assertEqual(sorted(c.value for c in case.encounter.comorbidities), ["Dementia", "Diabetes"])
        self.assertEqual([i.value for i in case.encounter.imaging], ["X-ray"])
        self.assertEqual([c.text for c in case.encounter.complaints], ["complaint 1."])
        self.assertTrue(all(o.entry_id == case.entries[0].entry_id for o in case.observations))
