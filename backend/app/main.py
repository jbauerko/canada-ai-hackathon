"""FastAPI app: patient cases that grow as information arrives.

Run (from backend/): uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
import asyncio
import re
import sqlite3
import uuid
from datetime import timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from typing import Literal

import httpx
from cohere_kit.client import InvalidResponse
from cohere.core import ApiError, ParsingError
from cohere.errors import BadRequestError, TooManyRequestsError
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import AwareDatetime

from . import agent, alerting, benchmarks, config, driver_notes, factor_overview, flags, guidance, next_steps, outcomes, intake_parse, ml_tool, patient_brief, patient_description, snapshot, translate, transcribe, vision, vocabulary
from . import case_store
from .case_store import CaseNotFound, CaseStore
from . import document_parse, evidence_draft, live_scoring, patient_export, review_queue
from .hdn_schema import ECG_VALUES, LAB_UNITS
from .optional_context import ContextBusy
from . import triage
from .schemas import (
    Alert,
    BaselineBenchmark,
    BriefResponse,
    DescriptionResponse,
    CaseCreate,
    DeleteResult,
    ProfileUpdate,
    DriverNoteRequest,
    DriverNoteResponse,
    Entry,
    EntryCreate,
    EntryParse,
    EntryParseRequest,
    EntryType,
    FactorOverview,
    Guidance,
    IntakeParse,
    IntakeParseRequest,
    ModelFlags,
    ModelPrediction,
    NextSteps,
    Outcome,
    PatientCase,
    PatientList,
    PatientProfile,
    RiskAssessment,
    RISK_FACTOR_LABELS,
    SimulationClock,
    Snapshot,
    Thresholds,
    TranscribeResponse,
    TranslateRequest,
    TranslateResponse,
    TriageAssessmentInput,
    TriageDraft,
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
    scorer = asyncio.create_task(live_scoring.worker(store))
    try:
        yield
    finally:
        scorer.cancel()
        with suppress(asyncio.CancelledError):
            await scorer


app = FastAPI(title="MI Risk Assessment API", lifespan=lifespan)

MAX_AUDIO_BYTES = 25 * 1024 * 1024  # contract cap: 25 MB
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # contract cap: 10 MB (Cohere caps a request at 20 MB total images)
ISO_639_1 = re.compile(r"^[a-z]{2}$")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3005"],  # Next.js dev servers
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def disable_patient_response_caching(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(("/cases", "/patients", "/review-queue")):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(sqlite3.OperationalError)
async def database_unavailable(_: Request, exc: sqlite3.OperationalError) -> JSONResponse:
    logger.exception("Database error")
    return JSONResponse(status_code=503, content={"detail": "Patient database unavailable; try again shortly"})


@app.exception_handler(TooManyRequestsError)
@app.exception_handler(InvalidResponse)
@app.exception_handler(ApiError)
@app.exception_handler(ParsingError)
@app.exception_handler(httpx.RequestError)
async def cohere_unavailable(_: Request, exc: Exception) -> JSONResponse:
    logger.warning("Cohere request failed: %s", type(exc).__name__)
    if isinstance(exc, TooManyRequestsError):
        return JSONResponse(status_code=503, content={"detail": "Cohere is rate-limited. Try again shortly."})
    if isinstance(exc, httpx.TimeoutException):
        return JSONResponse(status_code=504, content={"detail": "Cohere timed out. Try again shortly."})
    return JSONResponse(status_code=502, content={"detail": "Cohere could not complete the request."})


@app.exception_handler(ContextBusy)
async def optional_context_busy(_: Request, exc: ContextBusy) -> JSONResponse:
    return JSONResponse(status_code=503, headers={"Retry-After": "2"}, content={"detail": str(exc)})


@app.get("/health")
def health() -> dict:
    store.ping()  # a broken database fails the health check instead of passing it
    return {"ok": True}


@app.get("/config/thresholds", response_model=Thresholds)
def get_thresholds() -> Thresholds:
    """The configured cut-offs: INVESTIGATE_THRESHOLD ("worth investigating") and DISAGREEMENT_MARGIN."""
    return flags.current()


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
    as_of: AwareDatetime | None = Query(None, description="shared simulation time, including UTC offset"),
) -> PatientList:
    items, total = store.list_patients(q, limit, offset, sort, as_of)
    return PatientList(items=items, total=total, limit=limit, offset=offset)


@app.get("/simulation-clock", response_model=SimulationClock)
def get_simulation_clock() -> SimulationClock:
    return store.simulation_clock()


@app.get("/review-queue", response_model=review_queue.ReviewPage)
def get_review_queue(
    as_of: AwareDatetime | None = None,
    q: str | None = Query(None, max_length=100),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    rerank: bool = False,
) -> review_queue.ReviewPage:
    return review_queue.page(store, as_of or utcnow(), q, limit, offset, rerank)


@app.post("/cases/{case_id}/review", response_model=DeleteResult)
def record_review(case_id: str, body: review_queue.ReviewRequest) -> DeleteResult:
    try:
        review_queue.record(store, case_id, body)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    except review_queue.InvalidReview as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return DeleteResult(ok=True)


@app.get("/review-evidence/options")
def evidence_options() -> dict:
    return {"labs": LAB_UNITS, "ecg": ECG_VALUES}


@app.get("/cases/{case_id}/review-history")
def get_review_history(case_id: str, as_of: AwareDatetime | None = None) -> list[dict]:
    try:
        return review_queue.history(store, case_id, as_of or utcnow())
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")


@app.post("/cases/{case_id}/reviewed-evidence", response_model=DeleteResult)
def save_reviewed_evidence(case_id: str, body: live_scoring.Evidence) -> DeleteResult:
    try:
        live_scoring.save(store, case_id, body)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return DeleteResult(ok=True)


@app.get("/cases/{case_id}/score-status")
def get_score_status(case_id: str) -> dict:
    try:
        return live_scoring.status(store, case_id)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")


@app.post("/cases/{case_id}/rescore", response_model=DeleteResult)
def retry_score(case_id: str) -> DeleteResult:
    try:
        live_scoring.retry(store, case_id)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return DeleteResult(ok=True)


_cohere_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="cohere")


def _extract_and_map(note: str, triage: TriageAssessmentInput | None):
    """The note's risk-factor extraction and the triage form's vocabulary mapping are independent Cohere calls:
    run them side by side (about 5 s each) so a new chart waits for one call, not two. Both finish before any
    write. The mapping never raises (it falls back to exact matches); an extraction failure propagates."""
    if triage is None:
        return agent.extract(note), None
    mapping = _cohere_pool.submit(vocabulary.map_categories, triage)
    extraction = agent.extract(note)
    return extraction, mapping.result()


@app.post("/cases", response_model=PatientCase)
def create_case(body: CaseCreate, background: BackgroundTasks) -> PatientCase:
    # Extract first: if Cohere fails nothing has been written, so no half-created patient is left behind.
    extraction, categories = _extract_and_map(body.intake_note, body.triage)
    intake = Entry(
        entry_id=uuid.uuid4().hex,
        type=EntryType.intake,
        title="Initial intake",
        content=body.intake_note,
        created_at=utcnow(),
    )
    case = store.create_case(
        PatientProfile(name=body.name, age=body.age, sex=body.sex), intake, extraction, ml_tool.assess,
        triage=body.triage, categories=categories,
    )
    _evaluate_alerts(background, case, "Initial intake")
    return case


@app.get("/cases/{case_id}", response_model=PatientCase)
def get_case(case_id: str) -> PatientCase:
    return _case_or_404(case_id)


@app.post("/cases/{case_id}/entries", response_model=PatientCase)
def add_entry(case_id: str, body: EntryCreate, background: BackgroundTasks) -> PatientCase:
    _case_or_404(case_id)
    extraction, categories = _extract_and_map(body.content, body.triage)
    if body.occurred_at:
        stamped = body.occurred_at if body.occurred_at.tzinfo else body.occurred_at.replace(tzinfo=timezone.utc)
    else:
        # A note typed now belongs to the chart's own timeline: on a record from the past the wall clock would
        # drag the shared simulation clock out to today, so it is held inside the chart's scored window.
        stamped = utcnow()
        presented = store.presentation_time(case_id)
        if presented is not None:
            if presented.tzinfo is None:
                presented = presented.replace(tzinfo=timezone.utc)
            stamped = min(stamped, presented + timedelta(hours=case_store.PRIMARY_CUTOFF_HOURS))
    entry = Entry(
        entry_id=uuid.uuid4().hex,
        type=EntryType(body.type),
        title=body.title,
        content=body.content,
        created_at=stamped,
    )
    try:
        case = store.add_entry(case_id, entry, extraction, ml_tool.assess, triage=body.triage, categories=categories)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    _evaluate_alerts(background, case, body.title)
    return case


@app.patch("/cases/{case_id}/profile", response_model=PatientCase)
def update_profile(case_id: str, body: ProfileUpdate) -> PatientCase:
    """A clinician's edit of the chart's demographics, chief complaint, weight and height. Age and sex are model
    inputs, so changing either queues a fresh score."""
    try:
        rescore = store.update_profile(case_id, body)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if rescore:
        try:
            live_scoring.retry(store, case_id)
        except (ValueError, CaseNotFound):
            pass  # a chart the models cannot score has nothing to refresh
    return _case_or_404(case_id)


@app.delete("/cases/{case_id}", response_model=DeleteResult)
def delete_case(case_id: str) -> DeleteResult:
    """Remove the patient and every stored row about them (entries, factors, assessments, predictions)."""
    if not store.delete_case(case_id):
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    return DeleteResult(ok=True)


@app.post("/cases/{case_id}/document-parse", response_model=document_parse.DocumentBatch)
def parse_document(case_id: str, file: UploadFile = File(...)) -> document_parse.DocumentBatch:
    """Read one clinical document (PDF, scan or photo) into the follow-up form's fields plus model-ready lab and
    ECG drafts with their times. Nothing is saved."""
    _case_or_404(case_id)
    data = file.file.read(triage.MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(status_code=422, detail="The document is empty")
    if len(data) > triage.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The document exceeds 10 MB")
    try:
        return document_parse.parse(store, case_id, data)
    except document_parse.InvalidDocument as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except BadRequestError as exc:
        raise HTTPException(status_code=422, detail="Cohere could not read this document") from exc
    except TooManyRequestsError as exc:
        raise HTTPException(status_code=503, detail="Document parsing is rate-limited. Try again shortly.") from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Document OCR timed out. Try a smaller or clearer scan.") from exc
    except (ApiError, ParsingError, httpx.RequestError, InvalidResponse) as exc:
        logger.warning("Document parsing failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Document parsing failed. Try again or enter details manually.") from exc


@app.post("/transcribe", response_model=TranscribeResponse)
def transcribe_note(
    file: UploadFile = File(...), language: str = Form("en")
) -> TranscribeResponse:
    audio = file.file.read(MAX_AUDIO_BYTES + 1)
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
    if transcribe.is_silent(audio):
        raise HTTPException(status_code=422, detail="No speech detected in the recording; check the microphone and record again")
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
        return intake_parse.parse_note(body.text)
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503, detail="Intake parsing rate-limited; try again shortly"
        )
    except BadRequestError as e:
        raise HTTPException(status_code=422, detail=f"Intake parsing rejected: {e}")
    except (ApiError, ParsingError) as e:
        logger.exception("Intake parsing failed")
        raise HTTPException(status_code=502, detail=f"Intake parsing failed: {e}")


@app.post("/triage-parse", response_model=TriageDraft)
def parse_triage_sheet(file: UploadFile = File(...)) -> TriageDraft:
    data = file.file.read(triage.MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(status_code=422, detail="The triage sheet is empty")
    if len(data) > triage.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The triage sheet exceeds 10 MB")
    try:
        source_text = triage.transcribe_sheet(data)
    except triage.InvalidSheet as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except BadRequestError as exc:
        raise HTTPException(status_code=422, detail="Cohere could not read this triage sheet") from exc
    except TooManyRequestsError as exc:
        raise HTTPException(status_code=503, detail="Triage parsing is rate-limited. Try again shortly.") from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Document OCR timed out. Try a smaller or clearer scan.") from exc
    except (ApiError, ParsingError, httpx.RequestError, InvalidResponse) as exc:
        logger.warning("Triage OCR failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Document OCR failed. Try again or enter details manually.") from exc
    return _triage_mapping(source_text)


@app.post("/triage-map", response_model=TriageDraft)
def map_triage_sheet(body: IntakeParseRequest) -> TriageDraft:
    """Retry the field mapping using a previously recovered transcript."""
    return _triage_mapping(body.text)


def _triage_mapping(source_text: str) -> TriageDraft:
    try:
        intake = intake_parse.parse_triage_note(source_text)
    except (ApiError, ParsingError, httpx.RequestError, InvalidResponse) as exc:
        logger.warning("Triage field mapping failed: %s", type(exc).__name__)
        return TriageDraft(source_text=source_text, matches=[])
    return TriageDraft(source_text=source_text, intake=intake, matches=store.find_triage_name_matches(intake.name))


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
def transcribe_photo(file: UploadFile = File(...)) -> VisionResponse:
    image = file.file.read(MAX_IMAGE_BYTES + 1)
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
    translations = translate.translate_texts(body.texts, lang)
    model = translate.model_for(body.texts, lang)
    return TranslateResponse(translations=translations, model=model)


@app.get("/cases/{case_id}/outcome", response_model=Outcome)
def get_outcome(case_id: str) -> Outcome:
    """Reveal the outcome from the label files for this patient's dataset."""
    try:
        source, source_ref = store.source_identity(case_id)
    except CaseNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    return Outcome(had_mi=outcomes.had_mi(source_ref, source=source))


@app.get("/cases/{case_id}/flags", response_model=list[ModelFlags])
def get_flags(case_id: str) -> list[ModelFlags]:
    """The narrow-vs-embedding disagreement flag cached for each cutoff hour (empty for a patient the models have not
    both scored). Each row says which thresholds it was cached under and whether they are now `stale`."""
    cached = store.get_flags(case_id)
    if cached is None:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    return cached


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


@app.get("/cases/{case_id}/simulation", response_model=list[Snapshot])
def get_simulation(case_id: str) -> list[Snapshot]:
    """Load the recorded snapshots for playback in one request."""
    loaded = snapshot.load_record(store, case_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail=f"Unknown case {case_id}")
    complaint, raw = loaded
    if raw.presentation_time is None:
        raise HTTPException(status_code=404, detail="This patient has no time-resolved record to scrub through")
    predictions = store.get_predictions(case_id) or []
    return snapshot.simulation_frames(case_id, complaint, raw, predictions)


@app.get("/cases/{case_id}/risk", response_model=RiskAssessment)
def get_risk(case_id: str) -> RiskAssessment:
    case = _case_or_404(case_id)
    if case.risk is None:
        raise HTTPException(status_code=404, detail="No risk assessment yet")
    return case.risk


@app.get("/cases/{case_id}/factor-overview", response_model=FactorOverview)
def get_factor_overview(case_id: str) -> FactorOverview:
    case = _case_or_404(case_id)
    keys = tuple(sorted({f.key for f in case.risk_factors if f.present and f.key in RISK_FACTOR_LABELS}))
    return factor_overview.generate(keys)


@app.get("/cases/{case_id}/guidance", response_model=Guidance)
def get_guidance(case_id: str) -> Guidance:
    case = _case_or_404(case_id)
    try:
        return guidance.give(case, review_queue.clinician_concern(store, case_id), store=store)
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


@app.get("/cases/{case_id}/next-steps", response_model=NextSteps)
def get_next_steps(case_id: str) -> NextSteps:
    case = _case_or_404(case_id)
    try:
        return next_steps.give(case, store=store)
    except next_steps.NextStepsRetrievalEmpty as e:
        raise HTTPException(
            status_code=502, detail=f"Next steps unavailable: {e}"
        )
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503,
            detail="Next-steps service rate-limited; try again shortly",
        )
    except (ApiError, ParsingError, ValueError) as e:
        logger.exception("Next steps failed")
        raise HTTPException(status_code=502, detail=f"Next steps failed: {e}")


@app.post("/cases/{case_id}/driver-notes", response_model=DriverNoteResponse)
def get_driver_notes(case_id: str, body: DriverNoteRequest) -> DriverNoteResponse:
    """Return recorded values at the requested scoring cutoff."""
    case = _case_or_404(case_id)
    lang = (body.language or "en").strip().lower()
    if not ISO_639_1.match(lang):
        raise HTTPException(status_code=422, detail="language must be an ISO-639-1 code like 'en'")
    return driver_notes.give(store, case, body)


@app.post("/cases/{case_id}/evidence-draft", response_model=evidence_draft.EvidenceDraft)
def draft_evidence(case_id: str, body: IntakeParseRequest) -> evidence_draft.EvidenceDraft:
    """Lab and ECG drafts read from a note, in the reviewed-evidence shape, for the clinician to confirm and send
    to POST /cases/{id}/reviewed-evidence. Nothing is saved. Times are filled only when the note states them
    relative to presentation (or as a clock time) and the patient has a recorded presentation time."""
    _case_or_404(case_id)
    with store._conn() as conn:
        row = conn.execute("SELECT presentation_time FROM patients WHERE id=?", (case_id,)).fetchone()
    return evidence_draft.draft(body.text, row["presentation_time"] if row else None)


@app.post("/cases/{case_id}/brief", response_model=BriefResponse)
def get_patient_brief(case_id: str, as_of: AwareDatetime | None = None) -> BriefResponse:
    """The one-line patient brief for the summary ticker: age, sex and the documented findings as natural
    prose, machine-checked against the factor taxonomy so nothing undocumented is ever served. Decorates the
    deterministic summary; never replaces it."""
    case = _case_or_404(case_id)
    if as_of is not None:
        case = case.model_copy(update={"risk_factors": [
            factor for factor in case.risk_factors if factor.updated_at <= as_of
        ]})
    try:
        return BriefResponse(text=patient_brief.give(case))
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503,
            detail="Patient brief service rate-limited; try again shortly",
        )
    except (ApiError, ParsingError, ValueError) as e:
        # ValueError covers pydantic ValidationError and the anti-hallucination checks
        logger.exception("Patient brief failed")
        raise HTTPException(status_code=502, detail=f"Patient brief failed: {e}")


@app.get("/cases/{case_id}/description", response_model=DescriptionResponse)
def get_patient_description(case_id: str) -> DescriptionResponse:
    """The summary bar's one-sentence patient description: age, sex, admission reasons and the presenting
    complaint as natural prose, machine-checked (nothing undocumented, no invented numbers) and cached per
    inputs in the patient database. Replaces the bar's old repeats of the chart below it."""
    case = _case_or_404(case_id)
    with store._conn() as conn:
        reasons = [row[0] for row in conn.execute(
            "SELECT admission_reason FROM admission_reasons WHERE patient_id = ? ORDER BY admission_reason",
            (case_id,))]
    try:
        return patient_description.give(case, reasons, store=store)
    except TooManyRequestsError:
        raise HTTPException(
            status_code=503,
            detail="Patient description service rate-limited; try again shortly",
        )
    except (ApiError, ParsingError, ValueError) as e:
        # ValueError covers pydantic ValidationError and the anti-hallucination checks
        logger.exception("Patient description failed")
        raise HTTPException(status_code=502, detail=f"Patient description failed: {e}")


@app.post("/cases/{case_id}/exports/pdf")
def download_clinical_report(case_id: str, body: patient_export.ClinicalReport) -> Response:
    _case_or_404(case_id)
    return Response(
        patient_export.pdf(body),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="ClinicalHandoff.pdf"'},
    )


@app.post("/cases/{case_id}/exports/text", response_model=patient_export.TextReceipt)
def text_clinical_export(case_id: str, body: patient_export.TextExport) -> patient_export.TextReceipt:
    _case_or_404(case_id)
    return patient_export.text_export(body)


@app.post("/cases/{case_id}/exports/mms", response_model=patient_export.TextReceipt)
def text_clinical_pdf(case_id: str, body: patient_export.PdfExport) -> patient_export.TextReceipt:
    """The full report as one MMS carrying its PDF."""
    _case_or_404(case_id)
    return patient_export.pdf_export(body)


@app.api_route("/exports/files/{token}/{name}", methods=["GET", "HEAD"])
def export_file(token: str, name: str) -> Response:
    # Twilio fetches the PDF here (GET and HEAD) while queueing the message; the
    # token is the only credential and it expires with the export.
    document = patient_export.serve_pdf(token) if name == patient_export.PDF_FILENAME else None
    if document is None:
        raise HTTPException(status_code=404, detail="This report has expired")
    return Response(document, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{patient_export.PDF_FILENAME}"'})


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
