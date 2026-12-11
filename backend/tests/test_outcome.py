"""The on-demand outcome reveal: read from label files, never from or into the database."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, outcomes  # noqa: E402


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        Path(self.tmp.name, "labels_train.csv").write_text("genc_id,mi_6h\n1,1\n2,0\n")
        outcomes._labels.cache_clear()

    def test_reads_the_label_for_the_datasets_own_id(self):
        with mock.patch.object(config, "OUTCOME_LABELS_DIR", self.tmp.name):
            self.assertIs(outcomes.had_mi("1"), True)
            self.assertIs(outcomes.had_mi("2"), False)
            self.assertIsNone(outcomes.had_mi("3"))       # no label for this patient
            self.assertIsNone(outcomes.had_mi(None))      # an app-created patient has no dataset id

    def test_unavailable_when_not_configured_or_unreadable(self):
        with mock.patch.object(config, "OUTCOME_LABELS_DIR", ""):
            self.assertIsNone(outcomes.had_mi("1"))
        with mock.patch.object(config, "OUTCOME_LABELS_DIR", self.tmp.name + "/missing"):
            self.assertIsNone(outcomes.had_mi("1"))

    def test_endpoint_and_nothing_is_stored(self):
        from fastapi.testclient import TestClient
        from app import main
        from app.case_store import CaseStore
        db_path = str(Path(self.tmp.name) / "p.sqlite3")
        store = CaseStore(db_path); store.init()
        conn = sqlite3.connect(db_path)
        # A valid ISO created_at: loading the case surfaces it as entered_at (a datetime), so junk is rejected.
        conn.execute(
            "INSERT INTO patients (id, source, source_ref, created_at, updated_at) "
            "VALUES (?, 'x', '1', '2026-12-09T10:00:00+00:00', '2026-12-09T10:00:00+00:00')",
            ("a" * 32,),
        )
        conn.execute(
            "INSERT INTO patients (id, source, source_ref, created_at, updated_at) "
            "VALUES (?, 'demo_cohere', '1', '2026-12-09T10:00:00+00:00', '2026-12-09T10:00:00+00:00')",
            ("b" * 32,),
        )
        conn.commit(); conn.close()
        demo = Path(self.tmp.name, "demo")
        demo.mkdir()
        (demo / "labels_train.csv").write_text("genc_id,mi_6h\n1,0\n")
        with mock.patch.object(main, "store", store), mock.patch.object(config, "OUTCOME_LABELS_DIR", self.tmp.name), \
                mock.patch.object(config, "DEMO_LABELS_DIR", demo):
            client = TestClient(main.app)
            self.assertEqual(client.get("/cases/" + "a" * 32 + "/outcome").json(), {"had_mi": True})
            self.assertEqual(client.get("/cases/" + "b" * 32 + "/outcome").json(), {"had_mi": False})
            self.assertEqual(client.get("/cases/" + "0" * 32 + "/outcome").status_code, 404)
        conn = sqlite3.connect(db_path)
        cols = {r[1] for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'") for r in conn.execute(f"PRAGMA table_info({t})")}
        conn.close()
        self.assertFalse(cols & {"label", "mi_6h", "outcome", "had_mi"})


if __name__ == "__main__":
    unittest.main()
