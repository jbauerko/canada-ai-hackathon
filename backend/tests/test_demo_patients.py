"""The demo patients' timeline validator: a record is accepted only when its clock and its clinical story are coherent.

Run from backend/:  python -m unittest tests.test_demo_patients -v   (no network: nothing here calls Cohere)
"""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import make_cohere_patients as demo  # noqa: E402

BRIEF = next(b for b in demo.BRIEFS if b.slug == "nstemi-early-troponin")
NOTE = ("64-year-old man with three days of chest pressure on exertion, now constant. Smokes 10 cigarettes a day. "
        "Takes atorvastatin for high cholesterol. Denies diabetes. No family history was recorded.")


def good() -> demo.AuthoredPatient:
    vitals = [demo.VitalSet(hours=h, hr=hr, sbp=sbp, dbp=80, respiratory_rate=18, temperature=36.8)
              for h, hr, sbp in ((0, 92, 150), (1.0, 88, 146), (3.0, 84, 140))]
    normal = dict(rhythm="Normal sinus", st_segment="Normal", t_wave="Normal", q_wave="Normal",
                  affected_region="None", conduction_abnormality="None")
    ecgs = [demo.EcgRead(hours=0.15, **normal),
            demo.EcgRead(hours=3.1, **{**normal, "t_wave": "Inverted", "affected_region": "Anterior"})]
    panel = [demo.LabResult(test_name=n, value=v, collected_hours=0.4, resulted_hours=1.0) for n, v in
             (("creatinine", 90), ("urea", 5.5), ("glucose", 6.0), ("potassium", 4.2), ("sodium", 139), ("wbc", 8.0),
              ("haemoglobin", 140))]
    trop = [demo.LabResult(test_name=demo.TROPONIN, value=v, collected_hours=c, resulted_hours=c + 0.7)
            for v, c in ((14, 0.4), (85, 3.2), (210, 5.0))]
    notes = [demo.ClinicalNote(hours=1.2, type="lab", title="Bloods", content="First troponin 14 ng/L, below the limit."),
             demo.ClinicalNote(hours=3.3, type="diagnostic", title="Repeat ECG", content="New anterior T-wave inversion."),
             demo.ClinicalNote(hours=4.2, type="visit", title="Cardiology", content="Troponin 85 ng/L and rising.")]
    statements = [demo.FactorStatement(key=k, present=False, value=None, quote=None) for k in demo.RISK_FACTOR_KEYS
                  if k != "age_over_65"]
    for s in statements:
        if s.key == "smoking":
            s.present, s.value, s.quote = True, "10 per day", "Smokes 10 cigarettes a day"
        if s.key == "diabetes":
            s.quote = "Denies diabetes"
    return demo.AuthoredPatient(
        name=BRIEF.name, age=64, sex="male", hospital_num=5, complaint_text="exertional chest pressure",
        admission_reason="Chest discomfort", comorbidities=[], triage_note=NOTE, risk_factors=statements, vitals=vitals,
        ecgs=ecgs, labs=panel + trop, imaging=[demo.ImagingOrder(modality="X-ray", hours=1.0)], notes=notes)


class ValidatorTests(unittest.TestCase):
    def issues(self, patient) -> str:
        return " | ".join(demo.problems(patient, BRIEF))

    def test_a_coherent_record_passes_and_loads_as_a_raw_record(self):
        patient = good()
        self.assertEqual(demo.problems(patient, BRIEF), [])
        start = datetime(2026, 12, 8, 22, 30, tzinfo=timezone.utc)
        raw = demo.to_raw(patient, start, 3)  # also validates every vocabulary and unit
        self.assertEqual(raw.presentation_time, "2026-12-08T22:30:00Z")
        trop = [lab for lab in raw.labs if lab[1] == demo.TROPONIN]
        self.assertEqual([lab[2] for lab in trop], [14, 85, 210])
        self.assertTrue(all(lab[5] > lab[4] for lab in trop))  # resulted strictly after collected
        case = demo.to_case(patient, start, 3)
        self.assertEqual([e.type.value for e in case.entries], ["intake", "lab", "diagnostic", "visit"])
        self.assertEqual(case.entries[1].created_at, datetime(2026, 12, 8, 23, 42, tzinfo=timezone.utc))  # 1.2 h after arrival
        smoking = next(f for f in case.risk_factors if f.key == "smoking")
        self.assertTrue(smoking.present and smoking.quote in NOTE)

    def test_clock_errors_are_rejected(self):
        p = good()
        p.vitals[0].hours = 0.5
        self.assertIn("first vital sign set must be at hours 0", self.issues(p))
        p = good()
        p.ecgs[0].hours = 0.9
        self.assertIn("within 20 minutes", self.issues(p))
        p = good()
        p.labs[-1].resulted_hours = p.labs[-1].collected_hours + 0.1
        self.assertIn("turnaround", self.issues(p))
        p = good()
        p.labs[-1].resulted_hours = 6.5
        self.assertIn("result by hour 6", self.issues(p))
        p = good()
        p.notes[0].hours = 0.5  # a lab note before any result is back
        self.assertIn("cannot come before the first lab result", self.issues(p))
        p = good()
        p.notes[1].hours = 0.1  # a diagnostic note before any tracing, and out of order
        self.assertIn("diagnostic note", self.issues(p))

    def test_the_troponin_story_must_match_the_brief(self):
        p = good()
        [l for l in p.labs if l.test_name == demo.TROPONIN][0].value = 40  # an early value above the limit
        self.assertIn("first troponin must be below 26", self.issues(p))
        p = good()
        p.labs = [l for l in p.labs if l.test_name != demo.TROPONIN][:] + [
            l for l in p.labs if l.test_name == demo.TROPONIN][:2]
        self.assertIn("rise on every draw (at least 3 draws)", self.issues(p))
        p = good()
        for l in p.labs:
            if l.test_name == demo.TROPONIN:
                l.collected_hours, l.resulted_hours = 0.4 + 0.5 * p.labs.index(l) % 3, 0.4 + 0.5 * p.labs.index(l) % 3 + 0.7
        self.assertIn("at least 1 hour apart", self.issues(p))

    def test_quotes_must_be_verbatim_and_consistent(self):
        p = good()
        next(s for s in p.risk_factors if s.key == "smoking").quote = "He smokes ten a day"
        self.assertIn("not a verbatim substring", self.issues(p))
        p = good()
        next(s for s in p.risk_factors if s.key == "diabetes").present = True
        next(s for s in p.risk_factors if s.key == "diabetes").quote = "Denies diabetes"
        self.assertIn("risk factor diabetes and the comorbidity", self.issues(p))
        p = good()
        p.triage_note = p.triage_note.replace("64-year-old", "A man")
        self.assertIn("age as '64-year-old'", self.issues(p))

    def test_the_brief_fixes_who_the_patient_is(self):
        p = good()
        p.age = 70
        self.assertIn("age, sex and hospital_num must be exactly", self.issues(p))

    def test_every_brief_is_well_formed(self):
        self.assertEqual((len(demo.BRIEFS), sum(b.mi for b in demo.BRIEFS)), (10, 3))
        self.assertEqual(len({b.slug for b in demo.BRIEFS}), 10)
        for b in demo.BRIEFS:
            self.assertIn(b.trop, ("rising", "flat_high", "normal", "none"))
            self.assertEqual(b.mi, b.trop == "rising")  # only the MI patients have the rising pattern
            datetime.strptime(b.arrival, "%Y-%m-%dT%H:%M:%SZ")

    def test_extended_cohort_preserves_existing_ids_and_varies_evidence(self):
        cohort = demo.expanded_briefs()
        self.assertEqual(cohort[:10], demo.BRIEFS)
        self.assertEqual(len(cohort), 100)
        self.assertEqual(len({b.slug for b in cohort}), 100)
        self.assertEqual(len({b.name for b in cohort}), 100)
        self.assertEqual(tuple(b.name for b in cohort[10:]), demo.EXTENDED_NAMES)
        self.assertEqual(len({b.arrival for b in cohort}), 100)
        self.assertEqual(sum(b.mi for b in cohort), 21)
        self.assertTrue(any(b.mi and b.first_trop_below_limit for b in cohort))
        self.assertTrue(any(not b.mi and b.trop == "flat_high" for b in cohort))
        self.assertTrue(any(b.ecg_optional and b.trop == "none" for b in cohort))

    def test_batch_intake_expands_to_valid_model_records_for_every_brief(self):
        intake = demo.IntakeDraft(id="example", complaint="Reports difficulty with usual activities.",
                                  context="The symptoms began earlier today.", reason="Chest discomfort", pulse=95,
                                  systolic=120, diastolic=80, breaths=18, temperature=37, creatinine=85,
                                  white_count=9, haemoglobin=138, imaging=None)
        start = datetime(2026, 12, 10, 18, tzinfo=timezone.utc)
        for number, brief in enumerate(demo.expanded_briefs()[10:], start=11):
            with self.subTest(brief=brief.slug):
                patient = demo.expand_intake(brief, intake)
                self.assertEqual(demo.problems(patient, brief), [])
                demo.to_raw(patient, start, number)


if __name__ == "__main__":
    unittest.main()
