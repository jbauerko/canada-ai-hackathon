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

from . import agent, config, guidance, ml_tool, translate, transcribe, vision
from .case_store import CaseStore
from .schemas import (
    CaseCreate,
    Entry,
    EntryCreate,
    EntryType,
    Extraction,
    Guidance,
    PatientCase,
    PatientProfile,
    RiskAssessment,
    TranscribeResponse,
    TranslateRequest,
    TranslateResponse,
    VisionResponse,
    utcnow,
)

app = FastAPI(title="MI Risk Assessment API")
logger = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 25 * 1024 * 1024  # contract cap: 25 MB
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # contract cap: 10 MB (Cohere caps a request at 20 MB total images)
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


@app.post("/vision", response_model=VisionResponse)
async def transcribe_photo(file: UploadFile = File(...)) -> VisionResponse:
    image = await file.read()
    if not image:
        raise HTTPException(status_code=422, detail="Image file is empty")
    if len(image) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image file too large (max 10 MB)")
    try:
        filename = vision.resolve_image_name(image, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    try:
        text = vision.read_image(image, filename)
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503,
            detail="Vision service rate-limited; try again shortly",
        )
    except BadRequestError as e:
        # Cohere rejected the payload itself (e.g. corrupt image) — a client
        # error, not an upstream outage.
        raise HTTPException(status_code=422, detail=f"Vision request rejected: {e}")
    except (ApiError, ParsingError) as e:
        logger.exception("Vision transcription failed")
        raise HTTPException(status_code=502, detail=f"Vision transcription failed: {e}")
    if text.strip() == "NO READABLE TEXT":
        # The system prompt makes the model emit this exact sentinel when the
        # photo carries no readable text (without it, a textless image makes
        # Cohere return NO_VALID_RESPONSE_GENERATED, which maps to an opaque
        # 502). A bad photo is a client problem -> 422 so the UI can prompt
        # for a retake.
        raise HTTPException(
            status_code=422, detail="No readable text found in the image — retake the photo"
        )
    return VisionResponse(text=text)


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


@app.get("/cases/{case_id}/guidance", response_model=Guidance)
def get_guidance(case_id: str) -> Guidance:
    case = _case_or_404(case_id)
    try:
        return guidance.give(case)
    except guidance.GuidanceRetrievalEmpty as e:
        raise HTTPException(
            status_code=502, detail=f"Guideline context unavailable: {e}"
        )
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503,
            detail="Guideline service rate-limited; try again shortly",
        )
    except (ApiError, ParsingError, ValueError) as e:
        # ValueError covers pydantic ValidationError (its subclass) if the
        # model emits malformed JSON despite the forced schema -> 502.
        logger.exception("Guidance failed")
        raise HTTPException(status_code=502, detail=f"Guideline context failed: {e}")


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
