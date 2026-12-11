"""FastAPI app: patient cases that grow as information arrives.

Run: .venv/Scripts/uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
import re
import uuid

from cohere.core import ApiError, ParsingError
from cohere.errors import BadRequestError, TooManyRequestsError
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from . import agent, config, intake_parse, ml_tool, translate, transcribe
from .case_store import CaseStore
from .schemas import (
    CaseCreate,
    Entry,
    EntryCreate,
    EntryParse,
    EntryParseRequest,
    EntryType,
    Extraction,
    IntakeParse,
    IntakeParseRequest,
    PatientCase,
    PatientProfile,
    RiskAssessment,
    TranscribeResponse,
    TranslateRequest,
    TranslateResponse,
    utcnow,
)

app = FastAPI(title="MI Risk Assessment API")
# Uvicorn only configures its own loggers; the root logger defaults to WARNING,
# so without this the app's INFO audit lines (e.g. /intake-parse results) never
# print in dev.
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 25 * 1024 * 1024  # contract cap: 25 MB
ISO_639_1 = re.compile(r"^[a-z]{2}$")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Next.js dev server
    allow_methods=["*"],
    allow_headers=["*"],
)

store = CaseStore()


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/cases", response_model=PatientCase)
def create_case(body: CaseCreate) -> PatientCase:
    intake = Entry(
        entry_id=uuid.uuid4().hex,
        type=EntryType.intake,
        title="Initial intake",
        content=body.intake_note,
        created_at=utcnow(),
    )
    case = store.create(
        profile=PatientProfile(name=body.name, age=body.age, sex=body.sex),
        intake=intake,
    )
    extraction = _extract_and_assess(case.case_id, body.intake_note)
    if extraction.language is not None:
        store.set_entry_language(case.case_id, intake.entry_id, extraction.language)
    return _case_or_404(case.case_id)


@app.get("/cases/{case_id}", response_model=PatientCase)
def get_case(case_id: str) -> PatientCase:
    return _case_or_404(case_id)


@app.post("/cases/{case_id}/entries", response_model=PatientCase)
def add_entry(case_id: str, body: EntryCreate) -> PatientCase:
    _case_or_404(case_id)
    entry = Entry(
        entry_id=uuid.uuid4().hex,
        type=EntryType(body.type),
        title=body.title,
        content=body.content,
        created_at=utcnow(),
    )
    store.append_entry(case_id, entry)
    extraction = _extract_and_assess(case_id, body.content)
    if extraction.language is not None:
        store.set_entry_language(case_id, entry.entry_id, extraction.language)
    return _case_or_404(case_id)


@app.post("/transcribe", response_model=TranscribeResponse)
async def transcribe_note(
    file: UploadFile = File(...), language: str = Form("en")
) -> TranscribeResponse:
    audio = await file.read()
    if not audio:
        raise HTTPException(status_code=422, detail="Audio file is empty")
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio file too large (max 25 MB)")
    lang = language.strip().lower()
    if not ISO_639_1.match(lang):
        raise HTTPException(
            status_code=422, detail="language must be an ISO-639-1 code like 'en'"
        )
    try:
        filename = transcribe.resolve_audio_name(audio, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    try:
        text = transcribe.transcribe(audio, filename, lang)
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503,
            detail="Transcription service rate-limited; try again shortly",
        )
    except BadRequestError as e:
        # Cohere rejected the payload itself (e.g. corrupt audio) — a client
        # error, not an upstream outage.
        raise HTTPException(status_code=422, detail=f"Transcription rejected: {e}")
    except (ApiError, ParsingError) as e:
        logger.exception("Transcription failed")
        raise HTTPException(status_code=502, detail=f"Transcription failed: {e}")
    return TranscribeResponse(text=text)


@app.post("/intake-parse", response_model=IntakeParse)
def parse_intake_note(body: IntakeParseRequest) -> IntakeParse:
    """Split a pasted/dictated admission note into structured intake fields
    (through family history) plus the remaining free text."""
    try:
        parsed = intake_parse.parse_note(body.text)
        logger.info(
            "intake-parse request: %d chars, head=%r | result: name=%s age=%s sex=%s reason=%s pmh=%d meds=%d remaining=%d",
            len(body.text),
            body.text[:80],
            parsed.name,
            parsed.age,
            parsed.sex,
            parsed.reason,
            len(parsed.medical_history),
            len(parsed.medications),
            len(parsed.remaining_text),
        )
        return parsed
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503, detail="Intake parsing rate-limited; try again shortly"
        )
    except BadRequestError as e:
        raise HTTPException(status_code=422, detail=f"Intake parsing rejected: {e}")
    except (ApiError, ParsingError) as e:
        logger.exception("Intake parsing failed")
        raise HTTPException(status_code=502, detail=f"Intake parsing failed: {e}")


@app.post("/entry-parse", response_model=EntryParse)
def parse_entry_note(body: EntryParseRequest) -> EntryParse:
    """Split a pasted/dictated follow-up note into the structured entry fields
    (history sections plus vital signs, lab results and ECG findings)."""
    try:
        return intake_parse.parse_entry_note(body.text)
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503, detail="Entry parsing rate-limited; try again shortly"
        )
    except BadRequestError as e:
        raise HTTPException(status_code=422, detail=f"Entry parsing rejected: {e}")
    except (ApiError, ParsingError) as e:
        logger.exception("Entry parsing failed")
        raise HTTPException(status_code=502, detail=f"Entry parsing failed: {e}")


@app.post("/translate", response_model=TranslateResponse)
def translate_texts(body: TranslateRequest) -> TranslateResponse:
    lang = body.target_language.strip().lower()
    if not ISO_639_1.match(lang):
        raise HTTPException(
            status_code=422, detail="target_language must be an ISO-639-1 code like 'en'"
        )
    try:
        translations = translate.translate_texts(body.texts, lang)
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503,
            detail="Translation service rate-limited; try again shortly",
        )
    except (ApiError, ParsingError, ValueError) as e:
        logger.exception("Translation failed")
        raise HTTPException(status_code=502, detail=f"Translation failed: {e}")
    model = "identity" if lang == "en" else config.TRANSLATE_MODEL
    return TranslateResponse(translations=translations, model=model)


@app.get("/cases/{case_id}/risk", response_model=RiskAssessment)
def get_risk(case_id: str) -> RiskAssessment:
    case = _case_or_404(case_id)
    if case.risk is None:
        raise HTTPException(status_code=404, detail="No risk assessment yet")
    return case.risk


def _extract_and_assess(case_id: str, note: str) -> Extraction:
    """One extraction call over the new note, merge, re-assess."""
    extraction = agent.extract(note)
    store.merge_extraction(case_id, extraction)
    case = store.get(case_id)
    assert case is not None
    store.set_risk(case_id, ml_tool.assess(case))
    return extraction


def _case_or_404(case_id: str) -> PatientCase:
    case = store.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    return case
