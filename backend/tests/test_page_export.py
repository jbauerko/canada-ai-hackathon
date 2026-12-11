"""Texting the full report as its PDF: one MMS whose media is the report's own PDF."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from app import config, main, patient_export
from app.patient_export import ClinicalReport, PdfExport, ReportSection

REPORT = ClinicalReport(
    title="Clinical handoff", subject="Test Patient",
    intro=["66 years · Female", "Case ID: test"],
    sections=[ReportSection(heading="At a glance", lines=["Risk: 10%", "Troponin pending"])],
)
TWILIO = {"TWILIO_ACCOUNT_SID": "sid", "TWILIO_AUTH_TOKEN": "token", "TWILIO_PHONE_NUMBER": "+15550000000",
          "EXPORTS_BASE_URL": "https://example.test/"}


def configured(**overrides):
    values = {**TWILIO, **overrides}
    return [mock.patch.object(config, name, value) for name, value in values.items()]


class PdfCacheTests(unittest.TestCase):
    def tearDown(self):
        patient_export._PDF_CACHE.clear()

    def test_a_fresh_token_serves_its_pdf_and_an_expired_one_does_not(self):
        patient_export._PDF_CACHE["fresh"] = (patient_export.time.monotonic() + 60, b"%PDF-a")
        patient_export._PDF_CACHE["stale"] = (patient_export.time.monotonic() - 1, b"%PDF-gone")
        self.assertEqual(patient_export.serve_pdf("fresh"), b"%PDF-a")
        self.assertIsNone(patient_export.serve_pdf("stale"))
        self.assertIsNone(patient_export.serve_pdf("unknown"))

    def test_the_route_serves_the_pdf_to_get_and_head_with_its_filename(self):
        patient_export._PDF_CACHE["fresh"] = (patient_export.time.monotonic() + 60, b"%PDF-a")
        client = TestClient(main.app)
        url = f"/exports/files/fresh/{patient_export.PDF_FILENAME}"
        response = client.get(url)
        self.assertEqual((response.status_code, response.headers["content-type"], response.content),
                         (200, "application/pdf", b"%PDF-a"))
        self.assertEqual(response.headers["content-disposition"], 'inline; filename="ClinicalReport.pdf"')
        self.assertEqual(client.head(url).status_code, 200)  # Twilio validates media with HEAD as well as GET
        self.assertEqual(client.get("/exports/files/fresh/other.pdf").status_code, 404)
        self.assertEqual(client.get(f"/exports/files/missing/{patient_export.PDF_FILENAME}").status_code, 404)

    def test_the_filename_meets_twilio_rules(self):
        self.assertLessEqual(len(patient_export.PDF_FILENAME), 20)
        self.assertRegex(patient_export.PDF_FILENAME, r"^[A-Za-z0-9._-]+$")


class PdfExportTests(unittest.TestCase):
    body = PdfExport(phone="+14165550100", report=REPORT)

    def tearDown(self):
        patient_export._PDF_CACHE.clear()

    def test_bold_markers_render_and_html_stays_escaped(self):
        self.assertEqual(patient_export.report_markup("ECG | **+2.90 pp** | N/A"),
                         "ECG | <b>+2.90 pp</b> | N/A")
        self.assertEqual(patient_export.report_markup("<b>raw</b> & more"),
                         "&lt;b&gt;raw&lt;/b&gt; &amp; more")
        self.assertEqual(patient_export.report_markup("no pair, just a stray ** marker"),
                         "no pair, just a stray ** marker")
        self.assertEqual(patient_export.report_markup("two lines\n**bold**"),
                         "two lines<br/><b>bold</b>")

    def test_indic_runs_get_their_own_font_inside_a_bold_run(self):
        markup = patient_export.report_markup("**ਜੋਖਮ 5.2 pp**")
        self.assertEqual(markup, '<b><font name="NotoSansGurmukhi">ਜੋਖਮ</font> 5.2 pp</b>')

    def run_with(self, patches, fn):
        for p in patches:
            p.start()
        try:
            return fn()
        finally:
            for p in patches:
                p.stop()

    def test_unconfigured_twilio_and_unreachable_server_refuse_clearly(self):
        with self.assertRaisesRegex(Exception, "Twilio"):
            self.run_with(configured(TWILIO_ACCOUNT_SID="", TWILIO_AUTH_TOKEN="", TWILIO_PHONE_NUMBER=""),
                          lambda: patient_export.pdf_export(self.body))
        with self.assertRaisesRegex(Exception, "EXPORTS_BASE_URL"):
            self.run_with(configured(EXPORTS_BASE_URL=""), lambda: patient_export.pdf_export(self.body))

    def test_one_mms_carries_the_reports_own_pdf(self):
        sent = mock.Mock(status="queued")
        with mock.patch("twilio.rest.Client") as client:
            client.return_value.messages.create.return_value = sent
            receipt = self.run_with(configured(), lambda: patient_export.pdf_export(self.body))
        self.assertEqual((receipt.queued, receipt.total), (1, 1))
        kwargs = client.return_value.messages.create.call_args.kwargs
        self.assertEqual(kwargs["to"], "+14165550100")
        [url] = kwargs["media_url"]
        self.assertRegex(url, r"^https://example\.test/exports/files/[0-9a-f]{32}/ClinicalReport\.pdf$")
        token = url.split("/")[-2]
        document = patient_export.serve_pdf(token)
        self.assertTrue(document.startswith(b"%PDF"))  # the URL Twilio fetches serves the real report

    def test_a_rejected_send_is_reported_as_not_queued(self):
        with mock.patch("twilio.rest.Client") as client:
            client.return_value.messages.create.return_value = mock.Mock(status="failed")
            receipt = self.run_with(configured(), lambda: patient_export.pdf_export(self.body))
        self.assertEqual((receipt.queued, receipt.total), (0, 1))

    def test_a_pdf_over_the_mms_limit_is_refused(self):
        with mock.patch.object(patient_export, "pdf", return_value=b"x" * (patient_export.MMS_MAX_BYTES + 1)):
            with self.assertRaisesRegex(Exception, "5 MB"):
                self.run_with(configured(), lambda: patient_export.pdf_export(self.body))


if __name__ == "__main__":
    unittest.main()
