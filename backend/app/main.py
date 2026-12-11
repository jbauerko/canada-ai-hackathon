"""FastAPI app: patient cases that grow as information arrives.

Run: .venv/Scripts/uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from cohere.core import ApiError, ParsingError
from cohere.errors import BadRequestError, TooManyRequestsError
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from . import agent, config, copilot, guidance, ml_tool, translate, transcribe
from .case_store import CaseStore
from .schemas import (
    CaseCreate,
    CopilotReply,
    CopilotRequest,
    Entry,
    EntryCreate,
    EntryType,
    Extraction,
    Guidance,
    MissingInput,
    ModelInfo,
    PatientCase,
    PatientProfile,
    RiskAssessment,
    TranscribeResponse,
    TranslateRequest,
    TranslateResponse,
    WhatIfRequest,
    utcnow,
)

app = FastAPI(title="MI Risk Assessment API")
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
    extraction = _extract_and_assess(case.case_id, body.intake_note, intake.entry_id)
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
    extraction = _extract_and_assess(case_id, body.content, entry.entry_id)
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
        return guidance.build(case)
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503,
            detail="Guidance service rate-limited; try again shortly",
        )
    except (ApiError, ParsingError, ValueError) as e:
        # ValueError: empty retrieval or no citation survived validation.
        logger.exception("Guidance failed")
        raise HTTPException(status_code=502, detail=f"Guidance failed: {e}")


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


def _extract_and_assess(case_id: str, note: str, entry_id: str) -> Extraction:
    """Three extraction calls run in parallel over the new note (risk-factor
    chips, measurements, model-vocabulary encounter data); merge, re-assess."""
    with _cohere_errors("Extraction"), ThreadPoolExecutor(max_workers=3) as pool:
        factors_job = pool.submit(agent.extract, note)
        obs_job = pool.submit(agent.extract_observations, note, entry_id)
        enc_job = pool.submit(agent.extract_encounter, note, entry_id)
        extraction = factors_job.result()
        observations = obs_job.result()
        encounter = enc_job.result()
    store.merge_extraction(case_id, extraction)
    store.append_observations(case_id, observations)
    store.merge_encounter(case_id, encounter)
    case = store.get(case_id)
    assert case is not None
    store.set_risk(case_id, ml_tool.assess(case))
    return extraction


def _case_or_404(case_id: str) -> PatientCase:
    case = store.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    return case
