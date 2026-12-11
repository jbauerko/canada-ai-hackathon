"""The picture-message page export: the report's PDF rendered one page per MMS."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from app import config, main, patient_export
from app.patient_export import ClinicalReport, PageExport, ReportSection

REPORT = ClinicalReport(
    title="Clinical handoff", subject="Test Patient",
    intro=["66 years · Female", "Case ID: test"],
    sections=[ReportSection(heading="At a glance", lines=["Risk: 10%", "Troponin pending"])],
)


class PageImageTests(unittest.TestCase):
    def test_the_report_renders_one_png_per_page(self):
        pages = patient_export.page_images(REPORT)
        self.assertEqual(len(pages), 1)
        self.assertTrue(pages[0].startswith(b"\x89PNG\r\n\x1a\n"))


class PageCacheTests(unittest.TestCase):
    def test_a_fresh_token_serves_its_page_and_an_expired_one_does_not(self):
        patient_export._PAGE_CACHE["fresh"] = (patient_export.time.monotonic() + 60, [b"png-a", b"png-b"])
        patient_export._PAGE_CACHE["stale"] = (patient_export.time.monotonic() - 1, [b"gone"])
        self.assertEqual(patient_export.serve_page("fresh", 1), b"png-b")
        self.assertIsNone(patient_export.serve_page("fresh", 2))
        self.assertIsNone(patient_export.serve_page("stale", 0))
        self.assertIsNone(patient_export.serve_page("unknown", 0))
        patient_export._PAGE_CACHE.clear()

    def test_the_serving_route_answers_png_and_expires(self):
        patient_export._PAGE_CACHE["fresh"] = (patient_export.time.monotonic() + 60, [b"png-a"])
        try:
            client = TestClient(main.app)
            response = client.get("/exports/pages/fresh/0.png")
            self.assertEqual((response.status_code, response.headers["content-type"], response.content),
                             (200, "image/png", b"png-a"))
            self.assertEqual(client.get("/exports/pages/fresh/2.png").status_code, 404)
            self.assertEqual(client.get("/exports/pages/missing/0.png").status_code, 404)
            self.assertEqual(client.get("/exports/pages/fresh/0.jpg").status_code, 404)
        finally:
            patient_export._PAGE_CACHE.clear()


class PageExportTests(unittest.TestCase):
    def test_unconfigured_twilio_and_unreachable_server_refuse_clearly(self):
        body = PageExport(phone="+14165550100", report=REPORT)
        with mock.patch.object(config, "TWILIO_ACCOUNT_SID", ""), \
             mock.patch.object(config, "TWILIO_AUTH_TOKEN", ""), \
             mock.patch.object(config, "TWILIO_PHONE_NUMBER", ""):
            with self.assertRaisesRegex(Exception, "Twilio"):
                patient_export.page_export(body)
        with mock.patch.object(config, "TWILIO_ACCOUNT_SID", "sid"), \
             mock.patch.object(config, "TWILIO_AUTH_TOKEN", "token"), \
             mock.patch.object(config, "TWILIO_PHONE_NUMBER", "+15550000000"), \
             mock.patch.object(config, "EXPORTS_BASE_URL", ""):
            with self.assertRaisesRegex(Exception, "EXPORTS_BASE_URL"):
                patient_export.page_export(body)


if __name__ == "__main__":
    unittest.main()
