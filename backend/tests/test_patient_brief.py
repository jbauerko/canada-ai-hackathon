"""The patient brief: one closed-world line for the summary ticker.

Run from backend/:  python -m unittest tests.test_patient_brief -v   (no network, no model files)
"""
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import patient_brief  # noqa: E402
from app.case_store import CaseStore  # noqa: E402
from app.schemas import PatientCase, PatientProfile, RiskFactor, utcnow  # noqa: E402


def factor(key, label, present, value=None):
    return RiskFactor(key=key, label=label, present=present, value=value,
                      quote="documented" if present and value else None, updated_at=utcnow())


def case(age=68, sex="male", **factors):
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
            rows.append(factor(key, label, False))
    return PatientCase(case_id=uuid4().hex, profile=PatientProfile(name=None, age=age, sex=sex),
                       risk_factors=rows, entries=[])


class DocumentedTest(unittest.TestCase):
    def test_present_factors_with_their_details_age_factored_out(self):
        rows = patient_brief.documented(case(age=68, hypertension="Diagnosed 2015", smoking="20 pack-years"))
        self.assertEqual(rows, [{"finding": "Smoking", "detail": "20 pack-years"},
                                {"finding": "Hypertension", "detail": "Diagnosed 2015"}])

    def test_absent_factors_and_the_age_factor_are_omitted(self):
        rows = patient_brief.documented(case(age_over_65=None, diabetes=True))
        self.assertEqual(rows, [{"finding": "Diabetes"}])  # age_over_65 never appears; no detail without a value


class HallucinationCheckTest(unittest.TestCase):
    def test_documented_conditions_pass(self):
        present = {"hypertension", "smoking", "age_over_65"}
        text = "68-year-old man with a 20 pack-year smoking history and hypertension."
        self.assertEqual(patient_brief.undocumented_mentions(text, present), [])

    def test_undocumented_conditions_are_flagged(self):
        present = {"hypertension"}
        text = "68-year-old man with hypertension and diabetes."
        self.assertEqual(patient_brief.undocumented_mentions(text, present), ["diabetes"])

    def test_inflections_and_family_history_phrasing_are_caught(self):
        self.assertEqual(patient_brief.undocumented_mentions("a former smoker", set()), ["smoking"])
        self.assertEqual(patient_brief.undocumented_mentions(
            "family history of coronary artery disease", set()), ["family_history_cad"])

    def test_numbers_must_come_from_the_record(self):
        allowed = '{"age": 68, "documented": [{"finding": "Smoking", "detail": "20 pack-years"}]}'
        self.assertEqual(patient_brief.unbacked_numbers("20 pack-years since age 40", allowed), ["40"])
        self.assertEqual(patient_brief.unbacked_numbers("a 20 pack-year history", allowed), [])


class GiveTest(unittest.TestCase):
    def test_a_clean_reply_is_served(self):
        patient = case(age=68, hypertension="Diagnosed 2015")
        reply = mock.Mock()
        reply.text = "68-year-old man with hypertension, diagnosed 2015."
        with mock.patch.object(patient_brief, "_chat", return_value=reply) as chat:
            self.assertEqual(patient_brief.give(patient), "68-year-old man with hypertension, diagnosed 2015.")
            chat.assert_called_once()
            payload = chat.call_args.args[0]
            self.assertEqual(payload["age"], 68)
            self.assertEqual(payload["sex"], "male")

    def test_a_hallucinated_reply_is_never_served(self):
        patient = case(age=68, hypertension="Diagnosed 2015")
        for bad in ("68-year-old man with hypertension and diabetes.",
                    "68-year-old man with a 40 pack-year smoking history."):
            reply = mock.Mock()
            reply.text = bad
            with mock.patch.object(patient_brief, "_chat", return_value=reply), self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    patient_brief.give(patient)

    def test_no_findings_means_a_deterministic_brief_without_a_model_call(self):
        with mock.patch.object(patient_brief, "_chat") as chat:
            self.assertEqual(patient_brief.give(case(age=40, sex="female")), "40-year-old woman.")
            self.assertEqual(patient_brief.give(case(age=72, sex=None)), "72 years old.")
            self.assertEqual(patient_brief.give(case(age=None, sex="male")), "Man.")
            chat.assert_not_called()


class EndpointTest(unittest.TestCase):
    def test_the_endpoint_serves_and_never_serves_a_hallucination(self):
        from fastapi.testclient import TestClient
        from app import main
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = CaseStore(str(Path(tmp.name) / "p.sqlite3")); store.init()
        # create a patient through the store's real path
        from tests.test_store import entry, extraction
        from app import ml_tool
        created = store.create_case(PatientProfile(name="A"), entry("chest pain"), extraction(), ml_tool.assess)
        with mock.patch.object(main, "store", store):
            client = TestClient(main.app)
            with mock.patch.object(main.patient_brief, "give", return_value="68-year-old man with hypertension.") as give:
                response = client.post(f"/cases/{created.case_id}/brief")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"text": "68-year-old man with hypertension."})
                as_of = min(factor.updated_at for factor in created.risk_factors) - timedelta(seconds=1)
                response = client.post(f"/cases/{created.case_id}/brief", params={"as_of": as_of.isoformat()})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(give.call_args.args[0].risk_factors, [])
            with mock.patch.object(main.patient_brief, "give", side_effect=ValueError("hallucinated")):
                self.assertEqual(client.post(f"/cases/{created.case_id}/brief").status_code, 502)
            self.assertEqual(client.post("/cases/" + "0" * 32 + "/brief").status_code, 404)


if __name__ == "__main__":
    unittest.main()
