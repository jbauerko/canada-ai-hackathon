"""Document reading that needs no model: classification, header stamps, combined-PDF splitting."""
import io
import unittest
from contextlib import contextmanager
from datetime import timezone
from unittest import mock

from app import document_parse
from app.triage import text_layer


def _pdf(pages: list[list[str]]) -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    for lines in pages:
        y = 740
        for line in lines:
            pdf.drawString(50, y, line)
            y -= 18
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


TRIAGE = ["ED TRIAGE AND VITAL SIGNS", "ARRIVAL                    TRIAGE TIME", "10 Dec 2026 08:00 EST                  08:05 EST",
          "Blood pressure 148/92 mmHg", "Heart rate 98 beats/min", "Respiratory rate 24 breaths/min"]
LAB = ["INITIAL LABORATORY REPORT", "COLLECTION                    REPORTED", "10 Dec 2026 08:15 EST                  09:05 EST",
       "High-sensitivity troponin I 185 ng/L", "Creatinine 186 umol/L", "Sodium 136 mmol/L"]


class DocumentParseTests(unittest.TestCase):
    def test_classify_by_title(self):
        self.assertEqual(document_parse.classify("\n".join(TRIAGE)), "triage")
        self.assertEqual(document_parse.classify("\n".join(LAB)), "laboratory")

    def test_header_times_read_by_column_with_zone(self):
        document_time, found, _, zone = document_parse.stamps("\n".join(LAB))
        by_label = {s.label.upper(): s.at for s in found}
        collected = next(v for k, v in by_label.items() if "COLLECTION" in k)
        reported = next(v for k, v in by_label.items() if "REPORTED" in k)
        self.assertEqual(collected.astimezone(timezone.utc).strftime("%H:%M"), "13:15")
        self.assertEqual(reported.astimezone(timezone.utc).strftime("%H:%M"), "14:05")
        self.assertEqual(zone, "EST")
        self.assertIsNotNone(document_time)

    def test_combined_pdf_splits_into_documents(self):
        documents = document_parse.read(_pdf([TRIAGE, LAB]))
        self.assertEqual(len(documents), 2)
        self.assertEqual(document_parse.classify(documents[1][0]), "laboratory")

    def test_a_triage_form_is_timed_by_its_triage_time_not_its_arrival(self):
        class Rows(list):
            def fetchone(self):
                return None

        class Store:
            @contextmanager
            def _conn(self):
                yield mock.Mock(execute=lambda *args: Rows())

        with mock.patch.object(document_parse.intake_parse, "parse_entry_note", return_value=None):
            draft = document_parse.parse_one(Store(), "case", "\n".join(TRIAGE), "\n".join(TRIAGE))
        self.assertEqual(draft.document_type, "triage")
        self.assertEqual(draft.document_time.astimezone(timezone.utc).strftime("%H:%M"), "13:05")  # 08:05 EST, not 08:00

    def test_text_layer_none_for_blank_pdf(self):
        self.assertIsNone(text_layer(_pdf([[]])))
        self.assertIn("troponin", text_layer(_pdf([LAB])))


if __name__ == "__main__":
    unittest.main()
