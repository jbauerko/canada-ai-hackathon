"""Binary calls and the narrow-vs-embedding disagreement flag: decisions, configuration, cached flags, API.

Run from backend/:  python -m unittest discover -s tests -v
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, db, flags, ml_tool, snapshot  # noqa: E402
from app.case_store import CaseStore  # noqa: E402
from app.hdn_schema import RawRecord  # noqa: E402
from app.schemas import (  # noqa: E402
    Entry, EntryType, ExtractedFactor, Extraction, PatientProfile, RISK_FACTOR_KEYS, Thresholds, utcnow,
)

TH = Thresholds(investigate=0.10, margin=0.10)


class DecisionTests(unittest.TestCase):
    def test_a_binary_call_with_the_chance_it_is_right(self):
        flagged, clear = flags.decide(0.14, TH), flags.decide(0.04, TH)
        self.assertEqual((flagged.flagged, flagged.confidence), (True, 0.14))   # confident in "investigate" at the probability
        self.assertTrue(clear.flagged is False and abs(clear.confidence - 0.96) < 1e-12)  # and in "not flagged" at 1 - it

    def test_the_threshold_itself_is_flagged(self):
        self.assertTrue(flags.decide(0.10, TH).flagged)
        self.assertTrue(flags.decide(0.1 + 1e-12, TH).flagged)
        self.assertFalse(flags.decide(0.0999, TH).flagged)

    def test_the_threshold_is_configurable(self):
        low = Thresholds(investigate=0.05, margin=0.10)
        self.assertFalse(flags.decide(0.07, TH).flagged)
        self.assertTrue(flags.decide(0.07, low).flagged)


class DisagreementTests(unittest.TestCase):
    def test_kinds_and_precedence(self):
        cases = {
            (0.05, 0.20): "narrow_exceeds",   # +15 points: the flag that matters
            (0.12, 0.30): "narrow_exceeds",   # both flagged, but narrow is far higher
            (0.09, 0.11): "narrow_only",      # narrow flags, embedding does not, but not by the margin
            (0.30, 0.05): "embedding_only",   # the flag rests on the ECG and troponin
            (0.02, 0.03): "none",
            (0.40, 0.45): "none",             # both flag and are close
        }
        for (e, n), kind in cases.items():
            with self.subTest(embedding=e, narrow=n):
                self.assertEqual(flags.compare(e, n, TH).kind, kind)

    def test_boundary_values(self):
        self.assertEqual(flags.compare(0.05, 0.15, TH).kind, "narrow_exceeds")      # exactly the margin counts
        self.assertEqual(flags.compare(0.05, 0.1499, TH).kind, "narrow_only")      # a hair under does not
        self.assertEqual(flags.compare(0.10, 0.10, TH).kind, "none")               # both flagged at the threshold

    def test_which_kinds_raise_the_flag(self):
        raising = {k: flags.compare(e, n, TH).raises_flag for k, (e, n) in
                   {"narrow_exceeds": (.05, .20), "narrow_only": (.09, .11), "embedding_only": (.30, .05), "none": (.02, .03)}.items()}
        self.assertEqual(raising, {"narrow_exceeds": True, "narrow_only": True, "embedding_only": False, "none": False})

    def test_the_margin_is_configurable_and_the_record_says_what_was_used(self):
        d = flags.compare(0.05, 0.12, Thresholds(investigate=0.10, margin=0.05))
        self.assertEqual((d.kind, d.margin, d.threshold), ("narrow_exceeds", 0.05, 0.10))
        self.assertAlmostEqual(d.delta, 0.07)


class ConfigTests(unittest.TestCase):
    def test_defaults_and_overrides(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("INVESTIGATE_THRESHOLD", None)
            self.assertEqual(config._fraction("INVESTIGATE_THRESHOLD", 0.10), 0.10)
        with mock.patch.dict(os.environ, {"INVESTIGATE_THRESHOLD": "0.07"}):
            self.assertEqual(config._fraction("INVESTIGATE_THRESHOLD", 0.10), 0.07)
        with mock.patch.dict(os.environ, {"INVESTIGATE_THRESHOLD": "  "}):
            self.assertEqual(config._fraction("INVESTIGATE_THRESHOLD", 0.10), 0.10)

    def test_nonsense_is_refused_at_startup_not_silently_used(self):
        for bad in ("abc", "0", "1", "1.5", "-0.1", "10%"):
            with self.subTest(bad), mock.patch.dict(os.environ, {"INVESTIGATE_THRESHOLD": bad}):
                with self.assertRaises(ValueError):
                    config._fraction("INVESTIGATE_THRESHOLD", 0.10)

    def test_current_reads_the_configuration_each_time(self):
        with mock.patch.object(config, "INVESTIGATE_THRESHOLD", 0.2), mock.patch.object(config, "DISAGREEMENT_MARGIN", 0.3):
            self.assertEqual(flags.current(), Thresholds(investigate=0.2, margin=0.3))


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(Path(self.tmp.name) / "p.sqlite3")
        self.store = CaseStore(self.path)
        self.store.init()

    def patient(self, name, embedding, narrow, hours=(0.0, 6.0), baseline=None):
        extraction = Extraction(risk_factors=[ExtractedFactor(key=k, present=False) for k in RISK_FACTOR_KEYS])
        intake = Entry(entry_id=os.urandom(16).hex(), type=EntryType.intake, title="t", content="chest pain", created_at=utcnow())
        case = self.store.create_case(PatientProfile(name=name), intake, extraction, ml_tool.assess)
        at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        rows = []
        for h in hours:
            for model, p in (("embedding", embedding), ("embedding-narrow", narrow), ("base-unmasked", baseline)):
                if p is not None:
                    rows.append((case.case_id, model, h, p, .05, {"ECG": 1.0}, [("x", 1.0)], "a" * 64, at))
        with self.store.bulk_write() as conn:
            self.store.save_predictions(conn, rows)
            self.store.recompute_flags(conn, TH)
        return case.case_id

    def count(self, table):
        conn = db.connect(self.path)
        try:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            conn.close()


class CachedFlagTests(StoreCase):
    def test_the_flag_is_cached_with_the_predictions_as_its_own_row(self):
        pid = self.patient("A", .05, .20)
        rows = self.store.get_flags(pid)
        self.assertEqual([r.cutoff_hours for r in rows], [0.0, 6.0])
        r = rows[1]
        self.assertEqual((r.kind, r.raises_flag, r.narrow_exceeds, r.embedding_flagged, r.narrow_flagged),
                         ("narrow_exceeds", True, True, False, True))
        self.assertAlmostEqual(r.delta, .15)
        self.assertEqual((r.embedding_probability, r.narrow_probability, r.threshold, r.margin), (.05, .20, .10, .10))
        self.assertFalse(r.stale)

    def test_recomputing_replaces_rows_and_never_duplicates(self):
        pid = self.patient("A", .05, .20)
        with self.store.bulk_write() as conn:
            self.store.recompute_flags(conn, TH)
            self.store.recompute_flags(conn, TH)
        self.assertEqual(self.count("model_flags"), 2)  # one per cutoff
        self.assertEqual(len(self.store.get_flags(pid)), 2)

    def test_changing_a_threshold_marks_cached_flags_stale_until_recomputed(self):
        pid = self.patient("A", .05, .20)
        with mock.patch.object(config, "INVESTIGATE_THRESHOLD", 0.04):
            self.assertTrue(all(r.stale for r in self.store.get_flags(pid)))   # cached under 0.10
            with self.store.bulk_write() as conn:
                self.store.recompute_flags(conn)
            fresh = self.store.get_flags(pid)
            self.assertTrue(all(not r.stale and r.threshold == 0.04 for r in fresh))
            self.assertEqual(fresh[1].embedding_flagged, True)                  # 0.05 now clears the lower bar

    def test_a_patient_without_both_models_has_no_flag(self):
        pid = self.patient("OnlyEmbedding", .30, None)
        self.assertEqual(self.store.get_flags(pid), [])
        self.assertIsNone(self.store.get(pid).disagreement)
        self.assertIsNone(self.store.get_flags("0" * 32))

    def test_the_baseline_never_takes_part(self):
        pid = self.patient("A", .05, .20, baseline=.99)
        self.assertEqual({r.kind for r in self.store.get_flags(pid)}, {"narrow_exceeds"})

    def test_deleting_a_patient_removes_their_flags(self):
        a, b = self.patient("A", .05, .20), self.patient("B", .30, .05)
        self.assertTrue(self.store.delete_case(a))
        self.assertEqual(self.store.get_flags(b)[0].kind, "embedding_only")
        self.assertEqual(self.count("model_flags"), 2)  # only B's two cutoffs remain


class ReadPathTests(StoreCase):
    def test_the_case_carries_the_binary_call_and_the_disagreement(self):
        case = self.store.get(self.patient("A", .05, .20))
        self.assertEqual((case.decision.flagged, case.decision.probability), (False, .05))
        self.assertAlmostEqual(case.decision.confidence, .95)
        self.assertEqual((case.disagreement.kind, case.disagreement.raises_flag), ("narrow_exceeds", True))

    def test_a_mock_scored_patient_still_gets_a_binary_call(self):
        extraction = Extraction(risk_factors=[ExtractedFactor(key=k, present=False) for k in RISK_FACTOR_KEYS])
        intake = Entry(entry_id="a" * 32, type=EntryType.intake, title="t", content="x", created_at=utcnow())
        case = self.store.create_case(PatientProfile(), intake, extraction, ml_tool.assess)
        self.assertEqual(case.risk.model, "mock")
        self.assertIsNotNone(case.decision)
        self.assertIsNone(case.disagreement)

    def test_the_read_path_follows_the_configuration_immediately(self):
        pid = self.patient("A", .07, .07)
        self.assertFalse(self.store.get(pid).decision.flagged)
        with mock.patch.object(config, "INVESTIGATE_THRESHOLD", 0.05):
            self.assertTrue(self.store.get(pid).decision.flagged)   # no recompute needed for what the UI shows

    def test_the_patient_list_carries_the_verdict_and_the_flag(self):
        self.patient("Raised", .05, .20)
        self.patient("Expected", .30, .05)
        self.patient("Quiet", .02, .03)
        rows = {i.name: (i.flagged, i.flag) for i in self.store.list_patients()[0]}
        self.assertEqual(rows, {"Raised": (False, "narrow_exceeds"), "Expected": (True, "embedding_only"), "Quiet": (False, "none")})

    def test_the_snapshot_carries_the_call_and_the_flag_at_the_snapped_hour(self):
        pid = self.patient("A", .05, .20, hours=(0.0, 2.0, 6.0))
        preds = self.store.get_predictions(pid)
        raw = RawRecord(presentation_time="2024-01-01T08:00:00Z")
        snap = snapshot.reconstruct(pid, None, raw, preds, 2.4)
        self.assertEqual(snap.hours, 2.0)
        self.assertEqual((snap.decision.flagged, snap.disagreement.kind), (False, "narrow_exceeds"))


class ApiTests(StoreCase):
    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient
        from app import main
        patch = mock.patch.object(main, "store", self.store)
        patch.start()
        self.addCleanup(patch.stop)
        self.client = TestClient(main.app)

    def test_simulation_frames_match_the_individual_snapshots(self):
        case_id = self.patient("Simulation", .05, .20, hours=(0.0, 0.5, 6.0))
        with self.store.bulk_write() as conn:
            conn.execute("UPDATE patients SET presentation_time = ? WHERE id = ?", ("2026-01-01T08:00:00Z", case_id))
        endpoint = f"/cases/{case_id}"
        response = self.client.get(f"{endpoint}/simulation")
        self.assertEqual(response.status_code, 200)
        frames = response.json()
        self.assertEqual([frame["hours"] for frame in frames], [0.0, 0.5, 6.0])
        for frame in frames:
            self.assertEqual(self.client.get(f"{endpoint}/snapshot", params={"hours": frame["hours"]}).json(), frame)
        self.assertEqual(self.client.get(f"/cases/{'0' * 32}/simulation").status_code, 404)

    def test_thresholds_and_flags_are_exposed(self):
        self.assertEqual(self.client.get("/config/thresholds").json(), {"investigate": config.INVESTIGATE_THRESHOLD, "margin": config.DISAGREEMENT_MARGIN})
        pid = self.patient("A", .05, .20)
        body = self.client.get(f"/cases/{pid}/flags").json()
        self.assertEqual([r["kind"] for r in body], ["narrow_exceeds", "narrow_exceeds"])
        self.assertEqual(self.client.get("/cases/" + "0" * 32 + "/flags").status_code, 404)
        case = self.client.get(f"/cases/{pid}").json()
        self.assertEqual((case["decision"]["flagged"], case["disagreement"]["kind"]), (False, "narrow_exceeds"))


class MigrationTests(unittest.TestCase):
    def test_the_flags_table_rejects_nonsense(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "p.sqlite3")
            db.migrate(path)
            conn = db.connect(path)
            try:
                conn.execute("INSERT INTO patients (id, source, created_at, updated_at) VALUES (?, 'app', 't', 't')", ("a" * 32,))
                base = ("a" * 32, 6.0, .1, .1, .05, .2, 0, 1, .15, 1, "narrow_exceeds", 1, "t")
                sql = ("INSERT INTO model_flags (patient_id, cutoff_hours, investigate_threshold, disagreement_margin, "
                       "embedding_probability, narrow_probability, embedding_flagged, narrow_flagged, delta, narrow_exceeds, "
                       "kind, raises_flag, computed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)")
                conn.execute(sql, base)
                for bad in ((*base[:10], "maybe", *base[11:]), (*base[:2], 0, *base[3:]), (*base[:4], 1.5, *base[5:])):
                    with self.subTest(bad=bad[10]), self.assertRaises(sqlite3.IntegrityError):
                        conn.execute(sql.replace("(?,?,?,?,?,?,?,?,?,?,?,?,?)", "(?,?,?,?,?,?,?,?,?,?,?,?,?)"), (bad[0], 0.0, *bad[2:]))
                with self.assertRaises(sqlite3.IntegrityError):   # one flag per patient and cutoff
                    conn.execute(sql, base)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
