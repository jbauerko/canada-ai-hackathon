"""FastAPI app: patient cases that grow as information arrives.

Run (from backend/): uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
import re
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager

from cohere.core import ApiError, ParsingError
from cohere.errors import BadRequestError, TooManyRequestsError
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import agent, config, copilot, guidance, ml_tool, translate, transcribe, vision
from .case_store import CaseNotFound, CaseStore
from .schemas import (
    CaseCreate,
    CopilotReply,
    CopilotRequest,
    Entry,
    EntryCreate,
    EntryType,
    Encounter,
    Extraction,
    Guidance,
    MissingInput,
    ModelInfo,
    ModelPrediction,
    Observation,
    PatientCase,
    PatientList,
    PatientProfile,
    RiskAssessment,
    TranscribeResponse,
    TranslateRequest,
    TranslateResponse,
    VisionResponse,
    WhatIfRequest,
    utcnow,
)

store = CaseStore(config.DATABASE_PATH)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    version = store.init()  # migrate and verify the patient database before serving requests
    logger.info("Patient database ready (schema v%d) at %s", version, config.DATABASE_PATH)
    yield


app = FastAPI(title="MI Risk Assessment API", lifespan=lifespan)

MAX_AUDIO_BYTES = 25 * 1024 * 1024  # contract cap: 25 MB
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # contract cap: 10 MB (Cohere caps a request at 20 MB total images)
ISO_639_1 = re.compile(r"^[a-z]{2}$")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Next.js dev server
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(sqlite3.OperationalError)
async def database_unavailable(_: Request, exc: sqlite3.OperationalError) -> JSONResponse:
    logger.exception("Database error")
    return JSONResponse(status_code=503, content={"detail": "Patient database unavailable; try again shortly"})


@app.get("/health")
def health() -> dict:
    store.ping()  # a broken database fails the health check instead of passing it
    return {"ok": True}


@app.get("/patients", response_model=PatientList)
def list_patients(
    q: str | None = Query(None, max_length=100, description="matches name, id, admission reason, intake note"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> PatientList:
    items, total = store.list_patients(q, limit, offset)
    return PatientList(items=items, total=total, limit=limit, offset=offset)


@app.post("/cases", response_model=PatientCase)
def create_case(body: CaseCreate) -> PatientCase:
    intake = Entry(
        entry_id=uuid.uuid4().hex,
        type=EntryType.intake,
        title="Initial intake",
        content=body.intake_note,
        created_at=utcnow(),
    )
    # Extract first: if Cohere fails nothing has been written, so no half-created patient is left behind.
    extraction, observations, encounter = _extract_all(body.intake_note, intake.entry_id)
    return store.create_case(
        PatientProfile(name=body.name, age=body.age, sex=body.sex), intake, extraction, ml_tool.assess,
        observations, encounter,
    )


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
    extraction, observations, encounter = _extract_all(body.content, entry.entry_id)
    try:
        return store.add_entry(case_id, entry, extraction, ml_tool.assess, observations, encounter,
                               live_model=not ml_tool.model_info().is_mock)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")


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


@app.get("/cases/{case_id}/predictions", response_model=list[ModelPrediction])
def get_predictions(case_id: str) -> list[ModelPrediction]:
    """Every precomputed model prediction for the patient (all models, all cutoff hours). Empty for a patient who
    has no structured record to score. The case's own `risk` shows only the primary model's full-window prediction."""
    predictions = store.get_predictions(case_id)
    if predictions is None:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    return predictions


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


@app.get("/model", response_model=ModelInfo)
def get_model_info() -> ModelInfo:
    return ml_tool.model_info()


@app.post("/model/reload", response_model=ModelInfo)
def reload_model_artifact() -> ModelInfo:
    """Re-read the manifest after dropping a new model in (no restart)."""
    try:
        ml_tool.reload_model()
    except Exception as e:  # bad manifest / artifact: keep serving the old one
        logger.exception("Model reload failed")
        raise HTTPException(status_code=422, detail=f"Model reload failed: {e}")
    return ml_tool.model_info()


@app.get("/cases/{case_id}/missing-inputs", response_model=list[MissingInput])
def get_missing_inputs(case_id: str) -> list[MissingInput]:
    """Unknown model inputs ranked by how far they could move the score."""
    return ml_tool.missing_inputs(_case_or_404(case_id))


@app.post("/cases/{case_id}/what-if", response_model=RiskAssessment)
def what_if(case_id: str, body: WhatIfRequest) -> RiskAssessment:
    """Re-score with hypothetical evidence; the stored case is unchanged."""
    case = _case_or_404(case_id)
    if body.overrides:
        known = {f.name for f in ml_tool.model_info().features}
        unknown = sorted(set(body.overrides) - known)
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown model features: {unknown}")
    return ml_tool.what_if(case, body)


@app.post("/cases/{case_id}/copilot", response_model=CopilotReply)
def ask_copilot(case_id: str, body: CopilotRequest) -> CopilotReply:
    """Agentic clinician Q&A: Command A+ with tools over the model, what-if
    scenarios, missing-test ranking, guideline RAG and translation."""
    case = _case_or_404(case_id)
    if body.messages[-1].role != "user":
        raise HTTPException(status_code=422, detail="The last message must be from the user")
    with _cohere_errors("Copilot"):
        return copilot.ask(case, body.messages)


@contextmanager
def _cohere_errors(action: str):
    """Contract error mapping for Cohere calls on the case endpoints."""
    try:
        yield
    except TooManyRequestsError:
        raise HTTPException(status_code=503, detail=f"{action} rate-limited; try again shortly")
    except (ApiError, ParsingError, ValueError) as e:
        logger.exception("%s failed", action)
        raise HTTPException(status_code=502, detail=f"{action} failed: {e}")


def _extract_all(note: str, entry_id: str) -> tuple[Extraction, list[Observation], Encounter]:
    """Three extraction calls run in parallel over the new note: risk-factor chips, measurements, and encounter
    data in the model's vocabularies. Runs before any write, so a Cohere failure leaves nothing half-stored."""
    with _cohere_errors("Extraction"), ThreadPoolExecutor(max_workers=3) as pool:
        factors_job = pool.submit(agent.extract, note)
        obs_job = pool.submit(agent.extract_observations, note, entry_id)
        enc_job = pool.submit(agent.extract_encounter, note, entry_id)
        return factors_job.result(), obs_job.result(), enc_job.result()


def _case_or_404(case_id: str) -> PatientCase:
    case = store.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    return case
