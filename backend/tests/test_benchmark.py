"""The unmasked-baseline footnote: the tie-aware metric, the aggregate-only file, and the endpoint.

Run from backend/:  python -m unittest discover -s tests -v
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import benchmarks, evaluation, db  # noqa: E402
from app.schemas import BaselineBenchmark, BaselineCutoff  # noqa: E402


def benchmark() -> BaselineBenchmark:
    return BaselineBenchmark(
        baseline="base-unmasked", metric=benchmarks.METRIC, patients=100, mi_cases=10,
        by_cutoff=[BaselineCutoff(hours=0.0, found={"base-unmasked": 30.0, "embedding": 50.0}),
                   BaselineCutoff(hours=6.0, found={"base-unmasked": 80.0, "embedding": 80.0})])


class ShareOfMiTests(unittest.TestCase):
    def test_counts_the_mis_in_the_top_tenth(self):
        y = [1] * 4 + [0] * 16               # 20 patients, 4 MIs; the top 10% is 2 patients
        p = [.9, .8, .1, .1] + [.5] * 2 + [.01] * 14
        self.assertAlmostEqual(evaluation.share_of_mi_in_top(y, p), 50.0)  # the two highest are both MIs: 2 of 4

    def test_ties_at_the_cutoff_are_split_not_ordered(self):
        y = [1, 0, 0, 0, 0, 0, 0, 0, 0, 0] * 2          # 20 patients, 2 MIs, all scores identical
        p = [.3] * 20
        forward = evaluation.share_of_mi_in_top(y, p)
        backward = evaluation.share_of_mi_in_top(y[::-1], p)
        self.assertAlmostEqual(forward, backward)          # row order cannot change the answer
        self.assertAlmostEqual(forward, 10.0)              # chance: a tenth of the MIs in a tenth of the patients

    def test_a_saturated_model_is_not_flattered_by_row_order(self):
        # half the patients saturate at 1.0 and the MIs are spread evenly among them: no better than chance within the tie
        y = ([1, 0, 0, 0] * 5) + [0] * 80
        p = [1.0] * 20 + [0.0] * 80
        self.assertAlmostEqual(evaluation.share_of_mi_in_top(y, p, 0.10), 50.0)

    def test_rejects_unusable_input(self):
        with self.assertRaises(ValueError):
            evaluation.share_of_mi_in_top([0, 0, 0], [.1, .2, .3])   # no MIs: the share is undefined
        with self.assertRaises(ValueError):
            evaluation.share_of_mi_in_top([1, 0], [.1])


class BenchmarkFileTests(unittest.TestCase):
    def test_round_trip_and_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "unmasked_baseline.json"
            self.assertIsNone(benchmarks.load(path))
            benchmarks.save(benchmark(), path)
            self.assertEqual(benchmarks.load(path), benchmark())

    def test_the_file_holds_percentages_and_counts_only(self):
        text = benchmark().model_dump_json()
        for forbidden in ("encounter", "patient_id", "case_id", "label", "probability"):
            self.assertNotIn(forbidden, text)

    def test_the_committed_footnote_data_is_valid_and_covers_both_models(self):
        shipped = benchmarks.load()
        if shipped is None:
            self.skipTest("benchmark not computed yet (run scripts/score_patients.py)")
        self.assertEqual(shipped.baseline, "base-unmasked")
        for cutoff in shipped.by_cutoff:
            self.assertLessEqual({"base-unmasked", "embedding", "embedding-narrow"}, set(cutoff.found))
            self.assertTrue(all(0 <= v <= 100 for v in cutoff.found.values()))


class EndpointTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from app import main
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "b.json"
        patch = mock.patch.object(benchmarks, "PATH", self.path)
        patch.start()
        self.addCleanup(patch.stop)
        self.client = TestClient(main.app)
        # `load` binds its default path at definition time, so route the endpoint's call through the patched path
        original = benchmarks.load
        loader = mock.patch.object(main.benchmarks, "load", lambda: original(self.path))
        loader.start()
        self.addCleanup(loader.stop)

    def test_404_until_computed_then_the_data(self):
        self.assertEqual(self.client.get("/benchmarks/unmasked-baseline").status_code, 404)
        benchmarks.save(benchmark(), self.path)
        body = self.client.get("/benchmarks/unmasked-baseline").json()
        self.assertEqual((body["baseline"], body["by_cutoff"][0]["found"]["base-unmasked"]), ("base-unmasked", 30.0))


class NothingPerPatientIsStoredTests(unittest.TestCase):
    def test_the_database_has_no_place_for_a_baseline_or_an_outcome(self):
        """The footnote's baseline is compared and discarded: model_predictions only accepts what the scoring script
        stores for the trained models, and no table has an outcome column."""
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "p.sqlite3")
            db.migrate(path)
            conn = sqlite3.connect(path)
            columns = {(t, r[1]) for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                       for r in conn.execute(f"PRAGMA table_info({t})")}
            conn.close()
        self.assertFalse({c for _, c in columns} & {"label", "mi_6h", "outcome"})

    def test_the_real_database_holds_no_baseline_predictions(self):
        from app import config
        if not Path(config.DATABASE_PATH).exists():
            self.skipTest("no local database")
        conn = sqlite3.connect(f"file:{config.DATABASE_PATH}?mode=ro", uri=True)
        try:
            models = {m for (m,) in conn.execute("SELECT DISTINCT model FROM model_predictions")}
        finally:
            conn.close()
        self.assertNotIn("base-unmasked", models)  # compared, summarised as percentages, then discarded


if __name__ == "__main__":
    unittest.main()
