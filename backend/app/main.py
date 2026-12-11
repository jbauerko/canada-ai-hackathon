"""FastAPI app: patient cases that grow as information arrives.

Run (from backend/): uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
import re
import sqlite3
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from cohere.core import ApiError, ParsingError
from cohere.errors import BadRequestError, TooManyRequestsError

from . import agent, alerting, benchmarks, config, guidance, intake_parse, ml_tool, snapshot, translate, transcribe, vision
from .case_store import CaseNotFound, CaseStore
from .schemas import (
    Alert,
    BaselineBenchmark,
    CaseCreate,
    DeleteResult,
    Entry,
    EntryCreate,
    EntryParse,
    EntryParseRequest,
    EntryType,
    Guidance,
    IntakeParse,
    IntakeParseRequest,
    ModelPrediction,
    PatientCase,
    PatientList,
    PatientProfile,
    RiskAssessment,
    Snapshot,
    TranscribeResponse,
    TranslateRequest,
    TranslateResponse,
    VisionResponse,
    utcnow,
)

store = CaseStore(config.DATABASE_PATH)
# Uvicorn only configures its own loggers; the root logger defaults to WARNING,
# so without this the app's INFO audit lines (e.g. /intake-parse results) never
# print in dev.
logging.basicConfig(level=logging.INFO)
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


@app.get("/benchmarks/unmasked-baseline", response_model=BaselineBenchmark)
def get_unmasked_baseline() -> BaselineBenchmark:
    """Footnote data: how the unmasked baseline compares with the trained models (percentages only). 404 until
    scripts/score_patients.py has computed it."""
    benchmark = benchmarks.load()
    if benchmark is None:
        raise HTTPException(status_code=404, detail="Baseline benchmark not computed yet")
    return benchmark


@app.get("/patients", response_model=PatientList)
def list_patients(
    q: str | None = Query(None, max_length=100, description="matches name, id, admission reason, intake note"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    sort: Literal["recent", "risk", "name"] = Query(
        "recent",
        description=(
            "recent: most recently active first (default); risk: the primary model's full-window prediction "
            "first, falling back to the latest assessment, unscored last; name: alphabetical, unnamed last"
        ),
    ),
) -> PatientList:
    items, total = store.list_patients(q, limit, offset, sort)
    return PatientList(items=items, total=total, limit=limit, offset=offset)


@app.post("/cases", response_model=PatientCase)
def create_case(body: CaseCreate, background: BackgroundTasks) -> PatientCase:
    # Extract first: if Cohere fails nothing has been written, so no half-created patient is left behind.
    extraction = agent.extract(body.intake_note)
    intake = Entry(
        entry_id=uuid.uuid4().hex,
        type=EntryType.intake,
        title="Initial intake",
        content=body.intake_note,
        created_at=utcnow(),
    )
    case = store.create_case(
        PatientProfile(name=body.name, age=body.age, sex=body.sex), intake, extraction, ml_tool.assess
    )
    _evaluate_alerts(background, case, "Initial intake")
    return case


@app.get("/cases/{case_id}", response_model=PatientCase)
def get_case(case_id: str) -> PatientCase:
    return _case_or_404(case_id)


@app.post("/cases/{case_id}/entries", response_model=PatientCase)
def add_entry(case_id: str, body: EntryCreate, background: BackgroundTasks) -> PatientCase:
    _case_or_404(case_id)
    extraction = agent.extract(body.content)
    entry = Entry(
        entry_id=uuid.uuid4().hex,
        type=EntryType(body.type),
        title=body.title,
        content=body.content,
        created_at=utcnow(),
    )
    try:
        case = store.add_entry(case_id, entry, extraction, ml_tool.assess)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    _evaluate_alerts(background, case, body.title)
    return case


@app.delete("/cases/{case_id}", response_model=DeleteResult)
def delete_case(case_id: str) -> DeleteResult:
    """Remove the patient and every stored row about them (entries, factors, assessments, predictions)."""
    if not store.delete_case(case_id):
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    return DeleteResult(ok=True)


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


@app.get("/cases/{case_id}/snapshot", response_model=Snapshot)
def get_snapshot(
    case_id: str,
    hours: float = Query(snapshot.WINDOW_HOURS, ge=0, le=snapshot.WINDOW_HOURS,
                         description="hours after presentation; snapped down to the latest scored cutoff"),
) -> Snapshot:
    """The patient as of `hours` after presentation: only the data that existed by then (a lab counts once resulted)
    and each model's prediction at that moment. 404 for an unknown patient or one with no time-resolved record."""
    loaded = snapshot.load_record(store, case_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    complaint, raw = loaded
    try:
        return snapshot.reconstruct(case_id, complaint, raw, store.get_predictions(case_id) or [], hours)
    except snapshot.NoRecord:
        raise HTTPException(status_code=404, detail="This patient has no time-resolved record to scrub through")


@app.get("/cases/{case_id}/alerts", response_model=list[Alert])
def get_alerts(case_id: str) -> list[Alert]:
    """The patient's SMS alert log, newest first."""
    try:
        return store.list_alerts(case_id)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")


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


def _case_or_404(case_id: str) -> PatientCase:
    case = store.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    return case


def _evaluate_alerts(background: BackgroundTasks, case: PatientCase, trigger_title: str) -> None:
    """Queue the SMS alert rule for the assessment just committed. Never blocks the response."""
    if case.risk is None:
        return
    background.add_task(alerting.evaluate, store, case.case_id, case.profile.name, trigger_title, case.risk)
