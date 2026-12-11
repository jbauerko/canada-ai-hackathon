"""Driver-note evidence: pairing a risk driver with the patient's findings in that category.

Run from backend/:  python -m unittest tests.test_driver_notes -v   (no network, no model files)
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import driver_evidence, driver_notes, snapshot  # noqa: E402
from app.hdn_schema import RawRecord  # noqa: E402
from app.schemas import (  # noqa: E402
    ModelPrediction,
    PatientCase,
    PatientProfile,
    Snapshot,
    SnapshotEcg,
    SnapshotImaging,
    SnapshotLab,
    SnapshotVitals,
    utcnow,
)

CASE = PatientCase(
    case_id="c1",
    profile=PatientProfile(name=None, age=64, sex="male"),
    risk_factors=[],
    entries=[],
)
SNAP = Snapshot(
    case_id="c1", hours=2, requested_hours=2, cutoffs=[0, 2], presentation_time="", as_of_time="",
    complaint=" substernal chest pressure for 90 minutes",
    admission_reasons=["Chest discomfort"],
    comorbidities=["Diabetes", "Hypertension"],
    vitals=[SnapshotVitals(hours=0, values={"hr": 102.0, "sbp": 160.0})],
    labs=[
        SnapshotLab(test_name="High-sensitivity troponin I", unit="ng/L", collected_hours=1,
                    resulted_hours=1.75, status="resulted", value=480.0),
        SnapshotLab(test_name="creatinine", unit="umol/L", collected_hours=0.25,
                    resulted_hours=0.25, status="resulted", value=90.0),
        SnapshotLab(test_name="troponin, pending", unit="ng/L", collected_hours=2,
                    resulted_hours=6, status="pending", value=None),
    ],
    ecgs=[SnapshotEcg(hours=0.5, findings={"st_segment": "Elevation", "affected_region": "Anterior"})],
    imaging=[SnapshotImaging(order_id="i1", modality="X-ray", hours=1.5)],
    predictions=[],
)


class EvidenceTextTest(unittest.TestCase):
    def test_troponin_lists_resulted_values_only(self):
        text = driver_notes.evidence_text("Troponin", CASE, SNAP)
        self.assertIn("480 ng/L (1 h 45 min)", text)
        self.assertNotIn("pending", text)
        self.assertNotIn("creatinine", text)

    def test_other_labs_exclude_troponin(self):
        text = driver_notes.evidence_text("Laboratory results", CASE, SNAP)
        self.assertIn("creatinine 90 umol/L", text)
        self.assertNotIn("troponin", text.lower())

    def test_ecg_findings(self):
        text = driver_notes.evidence_text("ECG", CASE, SNAP)
        self.assertIn("30 min", text)
        self.assertIn("st segment: Elevation", text)
        self.assertIn("affected region: Anterior", text)

    def test_vitals_complaint_history_reasons_imaging(self):
        self.assertIn("hr 102", driver_notes.evidence_text("Vitals", CASE, SNAP))
        self.assertIn("sbp 160", driver_notes.evidence_text("Vitals", CASE, SNAP))
        self.assertIn("chest pressure", driver_notes.evidence_text("Presenting complaint", CASE, SNAP))
        self.assertEqual("Diabetes, Hypertension", driver_notes.evidence_text("Medical history", CASE, SNAP))
        self.assertEqual("Chest discomfort", driver_notes.evidence_text("Admission reason", CASE, SNAP))
        self.assertIn("X-ray at 1 h 30 min", driver_notes.evidence_text("Imaging orders", CASE, SNAP))

    def test_demographics_come_from_the_profile_without_a_snapshot(self):
        self.assertEqual("64 years old, male", driver_notes.evidence_text("Demographics", CASE, None))
        self.assertEqual("64 years old, male", driver_notes.evidence_text("age", CASE, None))

    def test_no_snapshot_means_no_findings(self):
        self.assertIsNone(driver_notes.evidence_text("Troponin", CASE, None))

    def test_unknown_category_is_none(self):
        self.assertIsNone(driver_notes.evidence_text("Something else", CASE, SNAP))

    def test_snapshot_driver_values_use_only_available_results_and_first_vitals(self):
        raw = RawRecord(
            presentation_time="2026-01-01T08:00:00Z",
            vitals=[
                ("2026-01-01T08:00:00Z", "hr", 102, "bpm"),
                ("2026-01-01T08:30:00Z", "hr", 78, "bpm"),
            ],
            labs=[("a", "High-sensitivity troponin I", 480, "ng/L",
                   "2026-01-01T08:00:00Z", "2026-01-01T09:00:00Z")],
        )
        predictions = [
            ModelPrediction(model="embedding", cutoff_hours=hour, probability=0.2,
                            baseline=0.05, group_drivers={"Troponin": 1.0, "Vitals": 2.0},
                            top_features=[], artifact_sha256="a" * 64, computed_at=utcnow())
            for hour in (0, 0.5, 1)
        ]
        early = snapshot.reconstruct("c1", None, raw, predictions, 0.5)
        late = snapshot.reconstruct("c1", None, raw, predictions, 1)
        self.assertEqual(early.driver_values["Troponin"], "Result pending")
        self.assertEqual(late.driver_values["Troponin"], "480 ng/L (1 h 00 min)")
        self.assertEqual(late.driver_values["Vitals"], "hr 102 bpm (0 min)")

    def test_snapshot_driver_sources_name_the_resource_behind_each_value(self):
        raw = RawRecord(
            presentation_time="2026-01-01T08:00:00Z",
            vitals=[("2026-01-01T08:00:00Z", "hr", 102, "bpm")],
            labs=[("a", "High-sensitivity troponin I", 480, "ng/L",
                   "2026-01-01T08:00:00Z", "2026-01-01T09:00:00Z")],
        )
        predictions = [
            ModelPrediction(model="embedding", cutoff_hours=hour, probability=0.2,
                            baseline=0.05, group_drivers={"Troponin": 1.0, "Vitals": 2.0},
                            top_features=[], artifact_sha256="a" * 64, computed_at=utcnow())
            for hour in (0, 0.5, 1)
        ]
        early = snapshot.reconstruct("c1", None, raw, predictions, 0.5)
        late = snapshot.reconstruct("c1", None, raw, predictions, 1)
        self.assertIn("collected 0 min", early.driver_sources["Troponin"])
        self.assertIn("result not yet available", early.driver_sources["Troponin"])
        self.assertEqual("High-sensitivity troponin I — collected 0 min, "
                         "resulted 1 h 00 min after presentation", late.driver_sources["Troponin"])
        self.assertEqual("Vital signs recorded 0 min after presentation", late.driver_sources["Vitals"])


class SourceTextTest(unittest.TestCase):
    def test_sources_mirror_the_value_selection(self):
        source = driver_evidence.source_text("Troponin", SNAP)
        self.assertIn("High-sensitivity troponin I", source)
        self.assertIn("collected 1 h 00 min", source)
        self.assertIn("resulted 1 h 45 min after presentation", source)
        self.assertNotIn("pending", source)

    def test_other_labs_list_each_lab(self):
        source = driver_evidence.source_text("Laboratory results", SNAP)
        self.assertEqual("creatinine — collected 15 min, resulted 15 min after presentation", source)

    def test_ecg_and_vitals_name_the_performing_record(self):
        self.assertEqual("ECG tracing performed 30 min after presentation",
                         driver_evidence.source_text("ECG", SNAP))
        self.assertEqual("Vital signs recorded 0 min after presentation",
                         driver_evidence.source_text("Vitals", SNAP))

    def test_complaint_history_reasons_and_imaging_name_their_records(self):
        self.assertEqual("Presenting complaint recorded at triage",
                         driver_evidence.source_text("Presenting complaint", SNAP))
        self.assertEqual("Medical history known at presentation",
                         driver_evidence.source_text("Medical history", SNAP))
        self.assertEqual("Admission reasons recorded at presentation",
                         driver_evidence.source_text("Admission reason", SNAP))
        self.assertEqual("X-ray ordered 1 h 30 min after presentation",
                         driver_evidence.source_text("Imaging orders", SNAP))

    def test_group_sources_cover_only_groups_with_evidence(self):
        predictions = [ModelPrediction(model="embedding", cutoff_hours=0, probability=0.2,
                                       baseline=0.05, group_drivers={"Troponin": 1.0, "Vitals": 2.0},
                                       top_features=[], artifact_sha256="a" * 64, computed_at=utcnow())]
        snap = SNAP.model_copy(update={"predictions": predictions})
        self.assertEqual(set(driver_evidence.group_sources(snap)), {"Troponin", "Vitals"})



if __name__ == "__main__":
    unittest.main()
