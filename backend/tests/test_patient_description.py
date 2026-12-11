"""The patient description: one closed-world sentence for the summary bar.

Run from backend/:  python -m unittest tests.test_patient_description -v   (no network, no model files)
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import patient_description  # noqa: E402
from app.case_store import CaseStore  # noqa: E402
from app.schemas import DescriptionResponse, PatientCase, PatientProfile, RiskFactor, utcnow  # noqa: E402


def factor(key, label, present, value=None):
    return RiskFactor(key=key, label=label, present=present, value=value,
                      quote="documented" if present and value else None, updated_at=utcnow())


def case(age=68, sex="male", complaint=None, **factors):
    defaults = {
        "smoking": ("smoking", "Smoking"), "diabetes": ("diabetes", "Diabetes"),
        "hypertension": ("hypertension", "Hypertension"), "hyperlipidemia": ("hyperlipidemia", "Hyperlipidemia"),
        "family_history_cad": ("family_history_cad", "Family history of CAD"),
        "prior_mi": ("prior_mi", "Prior myocardial infarction"), "obesity": ("obesity", "Obesity"),
        "ckd": ("ckd", "Chronic kidney disease"), "age_over_65": ("age_over_65", "Age over 65"),
        "alcohol_use": ("alcohol_use", "Alcohol use"),
    }
    rows = []
    for key, (k, label) in defaults.items():
        if key in factors:
            given = factors[key]
            rows.append(factor(k, label, True, given if isinstance(given, str) else None))
        else:
            rows.append(factor(k, label, False))
    return PatientCase(case_id=uuid4().hex, presenting_complaint=complaint,
                       profile=PatientProfile(name=None, age=age, sex=sex),
                       risk_factors=rows, entries=[])


class GiveTest(unittest.TestCase):
    def test_no_reasons_and_no_complaint_is_deterministic_without_a_model_call(self):
        with mock.patch.object(patient_description, "_chat") as chat:
            self.assertEqual(patient_description.give(case(age=40, sex="female"), []).text,
                             "40-year-old woman.")
            self.assertEqual(patient_description.give(case(age=72, sex=None), []).text, "72 years old.")
            self.assertEqual(patient_description.give(case(age=None, sex="male"), []).text, "Man.")
            chat.assert_not_called()

    def test_a_clean_reply_is_served(self):
        patient = case(age=68, complaint="chest pain and shortness of breath", hypertension=True)
        reply = mock.Mock()
        reply.text = "68-year-old man presenting with chest pain and shortness of breath."
        with mock.patch.object(patient_description, "_chat", return_value=reply) as chat:
            served = patient_description.give(patient, ["Chest pain", "Shortness of breath"])
            self.assertEqual(served.text, "68-year-old man presenting with chest pain and shortness of breath.")
            chat.assert_called_once()
            payload = chat.call_args.args[0]
            self.assertEqual(payload["age"], 68)
            self.assertEqual(payload["sex"], "male")
            self.assertEqual(payload["admission_reasons"], ["Chest pain", "Shortness of breath"])
            self.assertEqual(payload["presenting_complaint"], "chest pain and shortness of breath")

    def test_a_hallucinated_reply_is_never_served(self):
        patient = case(age=68, complaint="chest pain", hypertension=True)
        for bad in ("68-year-old man with chest pain and diabetes.",
                    "68-year-old man with chest pain for the last 40 years."):
            reply = mock.Mock()
            reply.text = bad
            with mock.patch.object(patient_description, "_chat", return_value=reply), self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    patient_description.give(patient, ["Chest pain"])


class CacheTest(unittest.TestCase):
    def test_the_description_is_generated_once_then_served_from_the_database(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = CaseStore(str(Path(tmp.name) / "d.sqlite3"))
        store.init()
        patient = case(complaint="chest pain")
        reply = mock.Mock()
        reply.text = "68-year-old man presenting with chest pain."
        with mock.patch.object(patient_description, "_chat", return_value=reply) as chat:
            first = patient_description.give(patient, ["Chest pain"], store=store)
            self.assertEqual(chat.call_count, 1)
            second = patient_description.give(patient, ["Chest pain"], store=store)
            self.assertEqual(first, second)
            self.assertEqual(chat.call_count, 1)  # the repeat was served from the patient database


class EndpointTest(unittest.TestCase):
    def test_the_endpoint_serves_and_never_serves_a_hallucination(self):
        from fastapi.testclient import TestClient
        from app import main
        from app.schemas import DescriptionResponse as Response
        from tests.test_store import entry, extraction
        from app import ml_tool
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = CaseStore(str(Path(tmp.name) / "p.sqlite3"))
        store.init()
        # create a patient through the store's real path
        created = store.create_case(PatientProfile(name="A"), entry("chest pain"), extraction(), ml_tool.assess)
        with mock.patch.object(main, "store", store):
            client = TestClient(main.app)
            with mock.patch.object(main.patient_description, "give",
                                   return_value=Response(text="68-year-old man presenting with chest pain.")):
                response = client.get(f"/cases/{created.case_id}/description")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"text": "68-year-old man presenting with chest pain."})
            with mock.patch.object(main.patient_description, "give", side_effect=ValueError("hallucinated")):
                self.assertEqual(client.get(f"/cases/{created.case_id}/description").status_code, 502)
            self.assertEqual(client.get("/cases/" + "0" * 32 + "/description").status_code, 404)


if __name__ == "__main__":
    unittest.main()
