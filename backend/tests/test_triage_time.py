"""The triage time is the assessment time, recorded once (no model call: the extraction is replaced)."""
import unittest
from unittest import mock

from app import intake_parse
from app.schemas import TriageFinding, TriageIntakeParse


def parsed(assessed: str | None) -> TriageIntakeParse:
    findings = [TriageFinding(label=label, value=value) for label, value in (
        ("Triage time", "08:05 EST"), ("Time of triage", "08:05"), ("Assessment time", "08:05"),
        ("Arrival", "10 Dec 2026 08:00 EST"), ("Triage category", "CTAS 2"), ("Reassessment time", "08:45"))]
    return TriageIntakeParse(assessed_at_local=assessed, additional_findings=findings, remaining_text="")


class TriageTimeTests(unittest.TestCase):
    def run_parse(self, assessed):
        with mock.patch.object(intake_parse, "extract", return_value=parsed(assessed)) as extract:
            result = intake_parse.parse_triage_note("triage sheet")
        return result, extract.call_args.kwargs["system"]

    def test_the_triage_time_is_kept_once_as_the_assessment_time(self):
        result, _ = self.run_parse("2026-12-10T08:05")
        self.assertEqual(result.assessed_at_local, "2026-12-10T08:05")
        self.assertEqual([f.label for f in result.additional_findings], ["Arrival", "Triage category", "Reassessment time"])

    def test_without_an_assessment_time_the_finding_is_not_lost(self):
        result, _ = self.run_parse(None)
        self.assertIn("Triage time", [f.label for f in result.additional_findings])

    def test_the_model_is_told_the_rule(self):
        _, system = self.run_parse(None)
        self.assertIn("The triage time IS the assessment time", system)
        self.assertIn("exactly once", system)


if __name__ == "__main__":
    unittest.main()
