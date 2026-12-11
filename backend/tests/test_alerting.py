"""SMS alerting: the threshold rule, the message text, the statuses, the endpoint.

Run from backend/:  python -m unittest discover -s tests -v
No network and no Twilio credentials: sends are mocked or recorded as skipped.
"""
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import alerting, config, db  # noqa: E402
from app.case_store import CaseNotFound, CaseStore  # noqa: E402
from app.schemas import (  # noqa: E402
    Alert, Entry, EntryType, ExtractedFactor, Extraction, PatientProfile, RISK_FACTOR_KEYS, RiskAssessment,
    utcnow,
)


def extraction() -> Extraction:
    return Extraction(risk_factors=[ExtractedFactor(key=k, present=False) for k in RISK_FACTOR_KEYS])


def note(title: str = "t", type_: EntryType = EntryType.visit, content: str = "chest pain") -> Entry:
    return Entry(entry_id=uuid.uuid4().hex, type=type_, title=title, content=content, created_at=utcnow())


def scorer(score: float):
    """An assess() that always returns the given score, so rule tests pick exact numbers."""
    return lambda case: RiskAssessment(score=score, ci_lower=0.1, ci_upper=0.9, drivers=[],
                                       imputed_fields=[], model="mock", assessed_at=utcnow())


class AlertingCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(Path(self.tmp.name) / "p.sqlite3")
        self.store = CaseStore(self.path)
        self.store.init()
        self.defaults = {"ALERT_THRESHOLD": 0.7, "TWILIO_ACCOUNT_SID": "",
                          "TWILIO_AUTH_TOKEN": "", "TWILIO_PHONE_NUMBER": "", "ALERT_PHONE_NUMBERS": ""}
        for name, value in self.defaults.items():
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def patch_config(self, **values):
        for name, value in values.items():
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def count(self, table):
        conn = db.connect(self.path)
        try:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            conn.close()

    def errors(self):
        conn = db.connect(self.path)
        try:
            return [row[0] for row in conn.execute("SELECT error FROM alerts ORDER BY id")]
        finally:
            conn.close()

    def make(self, score, title="Initial intake"):
        """Create a case scored `score` and run the alert rule exactly as main.py does."""
        case = self.store.create_case(PatientProfile(name="Grace"), note(title, EntryType.intake),
                                      extraction(), scorer(score))
        alerting.evaluate(self.store, case.case_id, case.profile.name, title, case.risk)
        return case

    def append(self, case, score, title="Follow-up"):
        updated = self.store.add_entry(case.case_id, note(title), extraction(), scorer(score))
        alerting.evaluate(self.store, updated.case_id, updated.profile.name, title, updated.risk)
        return updated


class RuleTests(AlertingCase):
    def test_the_first_threshold_crossing_fires(self):
        case = self.make(0.8)
        (alert,) = self.store.list_alerts(case.case_id)
        self.assertEqual((alert.score_before, alert.score_after, alert.score_threshold, alert.status),
                         (None, 0.8, 0.7, "skipped"))
        self.assertEqual(alert.trigger_title, "Initial intake")
        self.assertEqual(alert.message, alerting.build_message(case.case_id, "Grace", "Initial intake",
                                                                0.8, None, 0.7))

    def test_below_threshold_never_alerts(self):
        case = self.make(0.3)
        self.append(case, 0.69)  # just under the threshold: still nothing
        self.assertEqual(self.store.list_alerts(case.case_id), [])

    def test_staying_above_the_threshold_does_not_re_alert(self):
        case = self.make(0.75)  # upward crossing: the one alert
        self.append(case, 0.78)  # above the threshold, but no crossing
        self.assertEqual(len(self.store.list_alerts(case.case_id)), 1)
        self.append(case, 0.86)  # higher still, but still no crossing
        alerts = self.store.list_alerts(case.case_id)
        self.assertEqual([a.score_after for a in alerts], [0.75])  # newest first
        self.assertEqual(alerts[0].score_before, None)

    def test_a_dip_and_rise_is_a_new_crossing(self):
        case = self.make(0.75)
        self.append(case, 0.5)  # below the threshold: no alert
        self.append(case, 0.72)  # upward crossing from 0.5: fires again
        alerts = self.store.list_alerts(case.case_id)
        self.assertEqual([a.score_after for a in alerts], [0.72, 0.75])
        self.assertEqual(alerts[0].score_before, 0.5)


class MessageTests(AlertingCase):
    def test_message_text(self):
        self.assertEqual(
            alerting.build_message("f" * 32, "Grace", "Cardiology follow-up", 0.85, 0.55, 0.7),
            'MI RISK ALERT - Grace (case ffff)\n'
            'Risk 0.85, up from 0.55 after "Cardiology follow-up". Threshold 0.7.\n'
            "Open the case in MI Risk.",
        )
        self.assertEqual(
            alerting.build_message("f" * 32, None, "Initial intake", 0.8, None, 0.7),
            'MI RISK ALERT - patient (case ffff)\n'
            'Risk 0.8 after "Initial intake". Threshold 0.7.\n'
            "Open the case in MI Risk.",
        )

    def test_message_text_is_ascii(self):
        for name in ("Grace", None):
            message = alerting.build_message("f" * 32, name, "Cardiology follow-up", 0.85, 0.55, 0.7)
            self.assertTrue(message.isascii())
            self.assertLessEqual(len(message), 160)  # GSM-7 keeps one segment


class StatusTests(AlertingCase):
    def test_without_credentials_a_fired_alert_is_recorded_as_skipped(self):
        case = self.make(0.9)
        (alert,) = self.store.list_alerts(case.case_id)
        self.assertEqual(alert.status, "skipped")
        self.assertIn("MI RISK ALERT", alert.message)  # the would-be SMS is kept on the row
        self.assertEqual(self.errors(), [None])

    def test_a_twilio_acceptance_is_recorded_as_sent(self):
        self.patch_config(TWILIO_ACCOUNT_SID="AC123", TWILIO_AUTH_TOKEN="tok",
                          TWILIO_PHONE_NUMBER="+15550001111",
                          ALERT_PHONE_NUMBERS="+15551234567, +15559876543")
        with mock.patch("twilio.rest.Client") as client:
            case = self.make(0.9)
            (alert,) = self.store.list_alerts(case.case_id)
            self.assertEqual(alert.status, "sent")
            self.assertEqual(self.errors(), [None])
            sends = [c.kwargs for c in client.return_value.messages.create.call_args_list]
            self.assertEqual([s["to"] for s in sends], ["+15551234567", "+15559876543"])
            self.assertEqual([s["body"] for s in sends], [alert.message] * 2)
            self.assertTrue(all(s["from_"] == "+15550001111" for s in sends))

    def test_a_twilio_rejection_is_recorded_as_failed(self):
        self.patch_config(TWILIO_ACCOUNT_SID="AC123", TWILIO_AUTH_TOKEN="tok",
                          TWILIO_PHONE_NUMBER="+15550001111", ALERT_PHONE_NUMBERS="+15551234567")
        with mock.patch("twilio.rest.Client") as client:
            client.return_value.messages.create.side_effect = RuntimeError("400 invalid 'To' number")
            case = self.make(0.9)
            (alert,) = self.store.list_alerts(case.case_id)
            self.assertEqual(alert.status, "failed")
            self.assertEqual(self.errors(), ["400 invalid 'To' number"])

    def test_evaluation_of_an_unknown_case_does_not_raise(self):
        risk = RiskAssessment(score=0.9, drivers=[], imputed_fields=[], model="mock", assessed_at=utcnow())
        alerting.evaluate(self.store, "0" * 32, None, "Initial intake", risk)  # swallowed and logged
        self.assertEqual(self.count("alerts"), 0)


class StoreTests(AlertingCase):
    def test_unknown_cases(self):
        with self.assertRaises(CaseNotFound):
            self.store.list_alerts("0" * 32)
        with self.assertRaises(CaseNotFound):
            self.store.latest_assessments("0" * 32)
        with self.assertRaises(CaseNotFound):
            self.store.insert_alert("0" * 32, Alert(alert_id="a" * 32, score_after=0.9, score_threshold=0.7,
                                                    trigger_title="t", message="m", status="skipped",
                                                    created_at=utcnow()))

    def test_latest_assessments_are_newest_first(self):
        case = self.make(0.5)
        self.append(case, 0.6)
        self.assertEqual([r.score for r in self.store.latest_assessments(case.case_id)], [0.6, 0.5])
        self.assertEqual(self.store.latest_assessments(case.case_id, limit=1)[0].score, 0.6)

    def test_the_database_rejects_bad_alert_rows(self):
        case = self.make(0.8)
        conn = db.connect(self.path)
        try:
            good = {"alert_id": "a" * 32, "patient_id": case.case_id, "score_before": None, "score_after": 0.9,
                    "score_threshold": 0.7, "trigger_title": "t", "message": "m", "status": "skipped",
                    "error": None, "created_at": "t"}
            for over in ({"alert_id": "short"}, {"score_after": 1.5}, {"score_threshold": -0.1},
                         {"trigger_title": ""}, {"message": ""}, {"status": "queued"},
                         {"score_before": 2.0}, {"patient_id": "0" * 32}):
                with self.subTest(over=over), self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("INSERT INTO alerts (alert_id, patient_id, score_before, score_after, "
                                 "score_threshold, trigger_title, message, status, error, created_at) "
                                 "VALUES (:alert_id, :patient_id, :score_before, :score_after, "
                                 ":score_threshold, :trigger_title, :message, :status, :error, :created_at)",
                                 {**good, **over})
        finally:
            conn.close()

    def test_alerts_cascade_deleted_with_the_case(self):
        case = self.make(0.75)
        self.append(case, 0.5)  # no alert
        self.append(case, 0.86)  # crossing: a second alert
        self.assertEqual(self.count("alerts"), 2)
        self.assertTrue(self.store.delete_case(case.case_id))
        self.assertEqual(self.count("alerts"), 0)
        db.check_integrity(self.path)


class EndpointTests(AlertingCase):
    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient
        from app import main
        self.main = main
        for target in (mock.patch.object(main, "store", self.store),
                       mock.patch.object(main.agent, "extract", lambda text: extraction()),
                       mock.patch.object(main.ml_tool, "assess", scorer(0.85))):
            target.start()
            self.addCleanup(target.stop)
        self.client = TestClient(main.app)

    def test_the_background_rule_runs_after_the_write(self):
        created = self.client.post("/cases", json={"name": "Ada", "intake_note": "chest pain"})
        self.assertEqual(created.status_code, 200, created.text)
        case_id = created.json()["case_id"]
        alerts = self.client.get(f"/cases/{case_id}/alerts").json()
        self.assertEqual(len(alerts), 1)  # the background task evaluated the committed assessment
        self.assertEqual((alerts[0]["trigger_title"], alerts[0]["status"]), ("Initial intake", "skipped"))
        self.assertNotIn("error", alerts[0])  # the API shape is the contract's Alert

        added = self.client.post(f"/cases/{case_id}/entries",
                                 json={"type": "lab", "title": "Troponin resulted", "content": "high troponin"})
        self.assertEqual(added.status_code, 200, added.text)
        alerts = self.client.get(f"/cases/{case_id}/alerts").json()
        self.assertEqual(len(alerts), 1)  # 0.85 again: no crossing, no new alert
        self.assertEqual(alerts[0]["score_after"], 0.85)

    def test_alerts_endpoint_is_newest_first_and_404_for_unknown_cases(self):
        self.assertEqual(self.client.get("/cases/" + "0" * 32 + "/alerts").status_code, 404)
        case = self.make(0.75)
        self.append(case, 0.5, title="Better")
        self.append(case, 0.86, title="Troponin resulted")  # crossing from 0.5
        alerts = self.client.get(f"/cases/{case.case_id}/alerts").json()
        self.assertEqual([a["score_after"] for a in alerts], [0.86, 0.75])  # newest first
        self.assertEqual([a["trigger_title"] for a in alerts], ["Troponin resulted", "Initial intake"])

    def test_alerted_at_in_the_patient_summary(self):
        case = self.make(0.75)
        self.append(case, 0.5, title="Better")  # no new alert: still the first one
        (item,) = self.store.list_patients()[0]
        self.assertEqual(item.alerted_at, self.store.list_alerts(case.case_id)[0].created_at.isoformat())

        quiet = self.store.create_case(PatientProfile(name="Low"), note("x", EntryType.intake),
                                       extraction(), scorer(0.2))
        alerting.evaluate(self.store, quiet.case_id, "Low", "Initial intake", quiet.risk)
        by_name = {i.name: i.alerted_at for i in self.store.list_patients()[0]}
        self.assertIsNone(by_name["Low"])  # never alerted -> null, even after an evaluation


if __name__ == "__main__":
    unittest.main()
