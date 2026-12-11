import base64
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from cohere.types import ParseResponse
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app import intake_parse, main, triage
from app.case_store import CaseStore
from app.schemas import Extraction, TriageIntakeParse
from cohere_kit.client import InvalidResponse
from cohere_kit import parse


def sample_pdf(pages=1):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    data = BytesIO()
    writer.write(data)
    return data.getvalue()


class TriageUploadTest(unittest.TestCase):
    def test_pdf_upload_returns_editable_draft_and_never_writes(self):
        case_id = "a" * 32
        with tempfile.TemporaryDirectory() as directory:
            store = CaseStore(str(Path(directory) / "test.sqlite3"))
            with patch.object(main, "store", store), TestClient(main.app) as api:
                stamp = "2026-01-01T00:00:00Z"
                with store.bulk_write() as conn:
                    conn.execute(
                        "INSERT INTO patients (id, source, name, age, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (case_id, "app", "Maya Chen", 65, stamp, stamp),
                    )
                source = "Patient: Maya Chen\nTriage: 09:16\nCTAS: 3"
                intake = TriageIntakeParse(name="maya chen", age=65, reason="Chest discomfort", heart_rate=84,
                                           additional_findings=[{"label": "CTAS", "value": "3"}],
                                           remaining_text="Triage: 09:16")
                parsed = ParseResponse.model_validate({
                    "id": "sample", "finish_reason": "COMPLETE", "pages": [
                        {"type": "markdown", "index": 0, "markdown": {"content": source, "images": []}},
                    ],
                })
                with patch.object(parse, "get_client") as client, patch.object(
                    intake_parse, "parse_triage_note", return_value=intake
                ) as extract:
                    request = client.return_value.parse
                    request.return_value = parsed
                    response = api.post("/triage-parse", files={"file": ("triage.pdf", sample_pdf(), "application/pdf")})
                    self.assertEqual(response.status_code, 200, response.text)
                    image_url = request.call_args.kwargs["document"]["image_url"]
                    self.assertTrue(image_url.startswith("data:image/jpeg;base64,"))
                    self.assertTrue(base64.b64decode(image_url.split(",", 1)[1]).startswith(b"\xff\xd8\xff"))
                    extract.assert_called_once_with(source)

                self.assertEqual(response.json()["source_text"], source)
                self.assertEqual(response.json()["intake"]["heart_rate"], 84)
                self.assertEqual(response.json()["intake"]["additional_findings"], [{"label": "CTAS", "value": "3"}])
                self.assertEqual([match["case_id"] for match in response.json()["matches"]], [case_id])
                with store._conn() as conn:
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0], 1)
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 0)

    def test_excess_pages_are_rejected_before_cohere(self):
        with patch.object(triage, "parse_page") as client:
            with self.assertRaises(triage.InvalidSheet):
                triage.transcribe_sheet(sample_pdf(triage.MAX_PAGES + 1))
            client.assert_not_called()

    def test_field_mapping_failure_keeps_transcript_for_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            store = CaseStore(str(Path(directory) / "test.sqlite3"))
            with patch.object(main, "store", store), TestClient(main.app) as api, patch.object(
                triage, "transcribe_sheet", return_value="Pulse: 84 bpm"
            ) as ocr, patch.object(
                intake_parse, "parse_triage_note",
                side_effect=[InvalidResponse("empty"), TriageIntakeParse(heart_rate=84, remaining_text="")],
            ):
                first = api.post("/triage-parse", files={"file": ("triage.pdf", sample_pdf(), "application/pdf")})
                self.assertEqual(first.json(), {"source_text": "Pulse: 84 bpm", "intake": None, "matches": []})
                retry = api.post("/triage-map", json={"text": first.json()["source_text"]})
                self.assertEqual(retry.json()["intake"]["heart_rate"], 84)
                ocr.assert_called_once()

    def test_reviewed_intake_and_followup_use_explicit_sql_destinations(self):
        with tempfile.TemporaryDirectory() as directory:
            store = CaseStore(str(Path(directory) / "test.sqlite3"))
            with patch.object(main, "store", store), patch.object(
                main.agent, "extract", return_value=Extraction(risk_factors=[])
            ), patch.object(  # exact vocabulary matches only: no Cohere call in this test
                main.vocabulary, "map_categories", side_effect=main.vocabulary.exact
            ), TestClient(main.app) as api:
                assessment = {
                    "assessed_at": "2026-01-01T07:15:00-05:00", "complaint": "Chest pain",
                    "narrative": "Started while walking", "medical_history": ["Type 2 diabetes"],
                    "medications": ["Metformin"], "allergies": "Latex", "systolic_bp": 130, "diastolic_bp": 80,
                    "heart_rate": 85, "respiratory_rate": 18, "temperature_c": 36.9, "oxygen_saturation": 98,
                    "source_text": "Patient triage record", "additional_findings": [{"label": "CTAS", "value": "3"}],
                }
                response = api.post("/cases", json={"name": "Demo Patient", "age": 65, "sex": "female",
                                                    "intake_note": "Chest pain at triage", "triage": assessment})
                self.assertEqual(response.status_code, 200, response.text)
                case_id = response.json()["case_id"]
                response = api.post(f"/cases/{case_id}/entries", json={
                    "type": "visit", "title": "Reassessment", "content": "Repeat pulse 82",
                    "triage": {"assessed_at": "2026-01-01T07:30:00-05:00", "heart_rate": 82},
                })
                self.assertEqual(response.status_code, 200, response.text)
                with store._conn() as conn:
                    patient = conn.execute("SELECT * FROM patients WHERE id = ?", (case_id,)).fetchone()
                    self.assertEqual(patient["presentation_time"], "2026-01-01T12:15:00Z")
                    self.assertEqual(patient["presenting_complaint"], "Chest pain Started while walking")
                    self.assertEqual(conn.execute("SELECT admission_reason FROM admission_reasons").fetchone()[0],
                                     "Chest discomfort")
                    self.assertEqual(conn.execute("SELECT comorbidity FROM comorbidities").fetchone()[0], "Diabetes")
                    saved = conn.execute("SELECT * FROM triage_assessments WHERE source_text IS NOT NULL").fetchone()
                    self.assertEqual(saved["oxygen_saturation"], 98)
                    self.assertEqual(saved["allergies"], "Latex")
                    self.assertEqual(conn.execute("SELECT count(*) FROM vitals").fetchone()[0], 6)
                    self.assertEqual(
                        conn.execute("SELECT value FROM vitals WHERE measurement_time = '2026-01-01T12:30:00Z'").fetchone()[0],
                        82,
                    )
