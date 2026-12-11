"""Right-click edit and flag: PATCH /cases/{id}/profile and the clinician concern reaching the guidance call.

Run from backend/:  python -m unittest tests.test_profile_edit -v   (no network)
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import main, review_queue  # noqa: E402
from app.case_store import CaseStore  # noqa: E402
from app.schemas import Extraction, Guidance  # noqa: E402


class ProfileEditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = CaseStore(str(Path(self.tmp.name) / "p.sqlite3"))
        self.patches = [
            patch.object(main, "store", self.store),
            patch.object(main.agent, "extract", return_value=Extraction(risk_factors=[])),
            patch.object(main.vocabulary, "map_categories", side_effect=main.vocabulary.exact),
        ]
        for p in self.patches:
            p.start()
        self.api = TestClient(main.app).__enter__()
        triage = {"assessed_at": "2026-01-01T07:15:00-05:00", "complaint": "Chest pain",
                  "additional_findings": [{"label": "CTAS", "value": "3"}, {"label": "Weight", "value": "80 kg"}]}
        self.case_id = self.api.post("/cases", json={"name": "Demo", "age": 60, "sex": "male",
                                                     "intake_note": "Chest pain", "triage": triage}).json()["case_id"]

    def tearDown(self):
        self.api.__exit__(None, None, None)
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_other_entry_type_is_stored_and_listed(self):
        response = self.api.post(f"/cases/{self.case_id}/entries",
                                 json={"type": "other", "title": "Family call", "content": "Daughter phoned; arriving at 14:00."})
        self.assertEqual(response.status_code, 200, response.text)
        entries = self.api.get(f"/cases/{self.case_id}").json()["entries"]
        self.assertEqual(entries[-1]["type"], "other")

    def test_entry_can_carry_its_own_clinical_time(self):
        response = self.api.post(f"/cases/{self.case_id}/entries", json={
            "type": "visit", "title": "H&P", "content": "Exam: clear.", "occurred_at": "2026-01-01T13:25:00Z"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["entries"][-1]["created_at"].startswith("2026-01-01T13:25:00"))

    def test_a_note_typed_now_does_not_stretch_a_past_records_clock(self):
        before = self.api.get("/simulation-clock").json()["ends_at"]
        self.api.post(f"/cases/{self.case_id}/entries", json={"type": "visit", "title": "x", "content": "Wall clock note"})
        self.assertEqual(self.api.get("/simulation-clock").json()["ends_at"], before)

    def test_edit_changes_only_what_is_sent_and_rewrites_bmi(self):
        before = self.api.get(f"/cases/{self.case_id}").json()
        self.assertEqual(before["measurements"], {"weight_kg": 80.0, "height_cm": None})
        with patch.object(main.live_scoring, "retry") as retry:
            response = self.api.patch(f"/cases/{self.case_id}/profile",
                                      json={"name": "Renamed", "weight_kg": 90, "height_cm": 180})
            self.assertEqual(response.status_code, 200, response.text)
            retry.assert_not_called()  # name and body size are not model inputs
            body = response.json()
            self.assertEqual(body["profile"], {"name": "Renamed", "age": 60, "sex": "male"})
            self.assertEqual(body["measurements"], {"weight_kg": 90.0, "height_cm": 180.0})
            self.api.patch(f"/cases/{self.case_id}/profile", json={"age": 61})
            retry.assert_called_once()  # age is a model input
        with self.store._conn() as conn:
            labels = {f["label"]: f["value"] for f in __import__("json").loads(conn.execute(
                "SELECT additional_findings FROM triage_assessments").fetchone()[0])}
        self.assertEqual(labels["CTAS"], "3")  # untouched findings survive
        self.assertEqual(labels["BMI"], "27.8 kg/m²")

    def test_rejects_unknown_keys_and_out_of_range_values(self):
        for body in ({"colour": "red"}, {"age": 200}, {"weight_kg": 0}):
            self.assertEqual(self.api.patch(f"/cases/{self.case_id}/profile", json=body).status_code, 422)
        self.assertEqual(self.api.patch("/cases/" + "0" * 32 + "/profile", json={"age": 5}).status_code, 404)

    def test_flag_reason_reaches_guidance_until_removed(self):
        self.assertIsNone(review_queue.clinician_concern(self.store, self.case_id))
        flag = {"action": "escalate", "operator_label": "Dr A", "reason": "Looks unwell, father had MI"}
        response = self.api.post(f"/cases/{self.case_id}/review", json=flag)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(review_queue.clinician_concern(self.store, self.case_id), "Looks unwell, father had MI")
        with patch.object(main.guidance, "give", return_value=Guidance(narrative="n", citations=[], model="m")) as give:
            self.api.get(f"/cases/{self.case_id}/guidance")
            self.assertEqual(give.call_args.args[1], "Looks unwell, father had MI")
        self.api.post(f"/cases/{self.case_id}/review",
                      json={"action": "return_to_queue", "operator_label": "Dr A", "reason": "resolved"})
        self.assertIsNone(review_queue.clinician_concern(self.store, self.case_id))


if __name__ == "__main__":
    unittest.main()
