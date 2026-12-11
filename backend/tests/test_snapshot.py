"""Time-scrubbing snapshots: what was known at hour h, and the prediction at that moment.

Run from backend/:  python -m unittest tests.test_snapshot -v   (no network, no model files)
"""
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import ml_tool, snapshot  # noqa: E402
from app.case_store import CaseStore  # noqa: E402
from app.hdn_schema import RawRecord  # noqa: E402
from app.importer import build_case  # noqa: E402
from app.schemas import ModelPrediction, PatientProfile  # noqa: E402

START = "2025-03-01T08:00:00Z"
AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def stamp(hours: float) -> str:
    return datetime.fromtimestamp(datetime(2025, 3, 1, 8, tzinfo=timezone.utc).timestamp() + hours * 3600,
                                  tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record() -> RawRecord:
    raw = RawRecord(presentation_time=START, comorbidities=["Diabetes"], admission_reasons=["Chest discomfort"])
    raw.vitals = [(stamp(0.0), "hr", 90.0, "bpm"), (stamp(0.0), "sbp", 140.0, "mmHg"),
                  (stamp(2.0), "hr", 101.0, "bpm")]
    raw.ecgs = [(stamp(0.5), {"st_segment": "Elevation", "affected_region": "Anterior"})]
    # collected at 1.0 h, result back at 1.75 h; a creatinine that is back at once
    raw.labs = [("l1", "High-sensitivity troponin I", 480.0, "ng/L", stamp(1.0), stamp(1.75)),
                ("l2", "creatinine", 90.0, "umol/L", stamp(0.25), stamp(0.25))]
    raw.imaging = [("i1", "X-ray", stamp(1.5))]
    return raw


def predictions(grid=(0.0, 0.5, 1.0, 1.5, 2.0, 6.0)) -> list[ModelPrediction]:
    return [ModelPrediction(model=m, cutoff_hours=h, probability=min(0.05 + h / 10 + d, 1), baseline=0.05,
                            group_drivers={"ECG": 1.0}, top_features=[("ecg__x", 1.0)], artifact_sha256="a" * 64,
                            computed_at=AT)
            for m, d in (("embedding", 0.0), ("embedding-narrow", -0.01)) for h in grid]


class ReconstructTests(unittest.TestCase):
    def at(self, hours, grid=None):
        return snapshot.reconstruct("c" * 32, "crushing chest pain", record(),
                                    predictions(*([grid] if grid else [])), hours)

    def test_presentation_data_is_there_from_the_start_and_nothing_later_is(self):
        s = self.at(0)
        self.assertEqual((s.complaint, s.admission_reasons, s.comorbidities),
                         ("crushing chest pain", ["Chest discomfort"], ["Diabetes"]))
        self.assertEqual([v.values for v in s.vitals], [{"hr": 90.0, "sbp": 140.0}])
        self.assertEqual((s.ecgs, s.labs, s.imaging), ([], [], []))

    def test_data_arrives_when_its_time_is_reached(self):
        s = self.at(1.0)
        self.assertEqual([e.findings["st_segment"] for e in s.ecgs], ["Elevation"])
        self.assertEqual({lab.test_name for lab in s.labs}, {"creatinine", "High-sensitivity troponin I"})
        self.assertEqual(s.imaging, [])  # ordered at 1.5 h
        self.assertEqual(len(self.at(2.0).vitals), 2)

    def test_a_lab_is_pending_with_no_value_until_it_is_resulted(self):
        pending = {lab.test_name: lab for lab in self.at(1.5).labs}["High-sensitivity troponin I"]
        self.assertEqual((pending.status, pending.value), ("pending", None))
        self.assertNotIn("480", self.at(1.5).model_dump_json())  # the result cannot leak through any field
        done = {lab.test_name: lab for lab in self.at(2.0).labs}["High-sensitivity troponin I"]
        self.assertEqual((done.status, done.value, done.resulted_hours), ("resulted", 480.0, 1.75))

    def test_requests_snap_down_to_the_grid_and_data_follows_the_snapped_time(self):
        s = self.at(1.9)  # grid stops: 1.5 then 2.0
        self.assertEqual((s.hours, s.requested_hours), (1.5, 1.9))
        self.assertEqual([p.cutoff_hours for p in s.predictions], [1.5, 1.5])
        self.assertEqual([lab.status for lab in s.labs if lab.test_name.startswith("High")], ["pending"])  # not 1.9 h
        self.assertEqual(len(self.at(1.9).imaging), 1)  # ordered at exactly 1.5 h
        self.assertEqual(self.at(99).hours, 6.0)  # past the window clamps to its end
        self.assertEqual(self.at(-3).hours, 0.0)

    def test_both_models_are_returned_for_the_moment(self):
        self.assertEqual(sorted(p.model for p in self.at(1.0).predictions), ["embedding", "embedding-narrow"])

    def test_no_predictions_still_reconstructs_the_data_on_the_default_grid(self):
        s = snapshot.reconstruct("c" * 32, None, record(), [], 1.3)
        self.assertEqual((s.hours, s.predictions), (1.25, []))
        self.assertEqual(len(s.cutoffs), 25)

    def test_a_patient_with_no_presentation_time_has_no_record(self):
        with self.assertRaises(snapshot.NoRecord):
            snapshot.reconstruct("c" * 32, None, RawRecord(), [], 1.0)


class EndpointTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from app import main
        self.tmp = tempfile.TemporaryDirectory()
        self.store = CaseStore(str(Path(self.tmp.name) / "p.sqlite3"))
        self.store.init()
        case = build_case("77", "demo", 70, "male", "crushing chest pain", "Chest discomfort", ["diabetes"], AT)
        case = case.model_copy(update={"risk": ml_tool.assess(case)})
        self.pid = case.case_id
        with self.store.bulk_write() as conn:
            self.store.insert_imported(conn, case, created_at=AT, source="demo", source_ref="77", hospital_num=1,
                                       admission_reason="Chest discomfort", presenting_complaint="crushing chest pain",
                                       raw=record())
            self.store.save_predictions(conn, [(self.pid, p.model, p.cutoff_hours, p.probability, p.baseline,
                                                p.group_drivers, p.top_features, p.artifact_sha256, AT)
                                               for p in predictions()])
        self.patcher = mock.patch.object(main, "store", self.store)
        self.patcher.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.patcher.stop()
        self.tmp.cleanup()

    def test_round_trip_through_the_database(self):
        body = self.client.get(f"/cases/{self.pid}/snapshot", params={"hours": 1.2}).json()
        self.assertEqual((body["hours"], body["requested_hours"]), (1.0, 1.2))
        self.assertEqual(body["cutoffs"], [0.0, 0.5, 1.0, 1.5, 2.0, 6.0])
        self.assertEqual(body["complaint"], "crushing chest pain")
        self.assertEqual(body["ecgs"][0]["findings"], {"affected_region": "Anterior", "st_segment": "Elevation"})
        trop = [lab for lab in body["labs"] if lab["test_name"].startswith("High")][0]
        self.assertEqual((trop["status"], trop["value"]), ("pending", None))
        self.assertEqual(sorted((p["model"], p["cutoff_hours"]) for p in body["predictions"]),
                         [("embedding", 1.0), ("embedding-narrow", 1.0)])
        end = self.client.get(f"/cases/{self.pid}/snapshot").json()  # default: the end of the window
        self.assertEqual(end["hours"], 6.0)
        self.assertEqual([lab["status"] for lab in end["labs"]], ["resulted", "resulted"])

    def test_errors(self):
        self.assertEqual(self.client.get("/cases/" + "0" * 32 + "/snapshot").status_code, 404)
        self.assertEqual(self.client.get(f"/cases/{self.pid}/snapshot", params={"hours": 7}).status_code, 422)
        typed = self.store.create_case(PatientProfile(name="Typed"), self._intake(), self._extraction(), ml_tool.assess)
        r = self.client.get(f"/cases/{typed.case_id}/snapshot")  # created from a note: nothing to scrub through
        self.assertEqual(r.status_code, 404)
        self.assertIn("time-resolved", r.json()["detail"])

    @staticmethod
    def _intake():
        from app.schemas import Entry, EntryType, utcnow
        import uuid
        return Entry(entry_id=uuid.uuid4().hex, type=EntryType.intake, title="t", content="chest pain", created_at=utcnow())

    @staticmethod
    def _extraction():
        from app.schemas import Extraction, ExtractedFactor, RISK_FACTOR_KEYS
        return Extraction(risk_factors=[ExtractedFactor(key=k, present=False) for k in RISK_FACTOR_KEYS])


if __name__ == "__main__":
    unittest.main()
