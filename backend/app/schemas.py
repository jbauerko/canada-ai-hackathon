"""Pydantic contracts matching docs/api-contract.md, plus the structured
extraction shape the Cohere agent forces via JSON-schema output."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

Sex = Literal["male", "female"]

# Stable risk-factor taxonomy: key -> display label. One RiskFactor per key
# is tracked on every case (present and absent alike).
RISK_FACTOR_LABELS: dict[str, str] = {
    "smoking": "Smoking",
    "diabetes": "Diabetes",
    "hypertension": "Hypertension",
    "hyperlipidemia": "Hyperlipidemia",
    "family_history_cad": "Family history of CAD",
    "prior_mi": "Prior myocardial infarction",
    "obesity": "Obesity",
    "ckd": "Chronic kidney disease",
    "age_over_65": "Age over 65",
    "alcohol_use": "Alcohol use",
}
RISK_FACTOR_KEYS = tuple(RISK_FACTOR_LABELS)
FactorKey = Literal[RISK_FACTOR_KEYS]  # type: ignore[valid-type]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PatientProfile(BaseModel):
    name: str | None = None
    age: int | None = None
    sex: Sex | None = None


class Measurements(BaseModel):
    """Body measurements recorded at triage; BMI is derived on read."""
    weight_kg: float | None = None
    height_cm: float | None = None


class ProfileUpdate(BaseModel):
    """A clinician's correction to a chart. Only the fields sent change; null clears a clearable field."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, max_length=200)
    age: int | None = Field(default=None, ge=0, le=130)
    sex: Sex | None = None
    complaint: str | None = Field(default=None, max_length=500)
    weight_kg: float | None = Field(default=None, ge=1, le=500)
    height_cm: float | None = Field(default=None, ge=30, le=250)


class RiskFactor(BaseModel):
    key: str
    label: str
    present: bool
    value: str | None = None
    quote: str | None = None
    updated_at: datetime


class EntryType(str, Enum):
    intake = "intake"
    visit = "visit"
    lab = "lab"
    diagnostic = "diagnostic"
    other = "other"


class Entry(BaseModel):
    entry_id: str
    type: EntryType
    title: str
    content: str
    language: str | None = None  # ISO-639-1 of the note's detected language
    created_at: datetime
    recorded_at: datetime | None = None  # clinical assessment time when supplied separately


class Driver(BaseModel):
    feature: str
    contribution: float
    value: float | bool | None = None


class RiskAssessment(BaseModel):
    score: float
    ci_lower: float | None = None  # null when the model gives a point probability only
    ci_upper: float | None = None
    drivers: list[Driver]
    # "log_odds" for the mock scorer; "probability_points" for the trained models (contributions sum to
    # score minus baseline, in percentage points)
    driver_unit: Literal["log_odds", "probability_points"] = "log_odds"
    imputed_fields: list[str]
    model: str = "mock"
    assessed_at: datetime


class ModelPrediction(BaseModel):
    """One model's precomputed risk for a patient at one cutoff hour."""
    model: str
    cutoff_hours: float
    probability: float
    baseline: float  # the model's score with no evidence at that cutoff
    group_drivers: dict[str, float]  # evidence group -> signed contribution in probability points (percent)
    top_features: list[tuple[str, float]]  # the largest single features, same unit
    artifact_sha256: str  # fingerprint of the model artifact that produced it
    computed_at: datetime


class SnapshotVitals(BaseModel):
    hours: float
    values: dict[str, float]  # vital type (hr, sbp, ...) -> value, for one measurement time


class SnapshotLab(BaseModel):
    test_name: str
    unit: str
    collected_hours: float
    resulted_hours: float
    status: Literal["resulted", "pending"]
    value: float | None  # null while pending: a result is never shown before it is available


class SnapshotEcg(BaseModel):
    hours: float
    findings: dict[str, str]  # only the fields the tracing states


class SnapshotImaging(BaseModel):
    order_id: str
    modality: str
    hours: float


class Snapshot(BaseModel):
    """What was known about a patient `hours` after presentation, with each model's prediction at that moment."""
    case_id: str
    hours: float  # the requested time snapped down to the prediction grid; data and predictions both use it
    requested_hours: float
    cutoffs: list[float]  # the grid the patient has predictions for, ascending (the slider's stops)
    presentation_time: str
    as_of_time: str
    complaint: str | None
    admission_reasons: list[str]
    comorbidities: list[str]
    vitals: list[SnapshotVitals]
    labs: list[SnapshotLab]
    ecgs: list[SnapshotEcg]
    imaging: list[SnapshotImaging]
    predictions: list[ModelPrediction]  # one per model, at `hours`
    driver_values: dict[str, str] = Field(default_factory=dict)  # recorded evidence by model evidence group
    driver_sources: dict[str, str] = Field(default_factory=dict)  # provenance for driver_values: the recorded resource (lab, ECG, vitals, triage) behind each group's value
    decision: Decision | None = None  # the embedding model's call at `hours`
    narrow_decision: Decision | None = None
    disagreement: Disagreement | None = None  # narrow vs embedding at `hours`


class PatientCase(BaseModel):
    case_id: str
    entered_at: datetime | None = None  # recorded presentation or, for an untimed chart, its creation time
    presenting_complaint: str | None = None
    profile: PatientProfile
    measurements: Measurements = Field(default_factory=Measurements)
    risk_factors: list[RiskFactor]
    entries: list[Entry]
    risk: RiskAssessment | None = None  # the primary risk (the embedding model's when it has scored the patient)
    # Every trained model's full-window prediction, in display order, for side-by-side display. Empty for a patient
    # the models have not scored.
    model_risks: list[RiskAssessment] = Field(default_factory=list)
    decision: Decision | None = None  # the primary risk as a binary call with a confidence
    narrow_decision: Decision | None = None
    disagreement: Disagreement | None = None  # narrow vs embedding at the full window; null unless both have scored


FlagKind = Literal["none", "narrow_exceeds", "narrow_only", "embedding_only"]


class Thresholds(BaseModel):
    """The two configurable cut-offs (backend env INVESTIGATE_THRESHOLD and DISAGREEMENT_MARGIN)."""
    investigate: float = Field(gt=0, lt=1)  # embedding probability at or above this = worth investigating
    margin: float = Field(gt=0, lt=1)  # narrow exceeds embedding when higher by at least this (probability points)


class Decision(BaseModel):
    """A model's call as a binary with a confidence, instead of a point estimate."""
    flagged: bool  # worth investigating
    confidence: float  # chance the call is right: the probability when flagged, one minus it when not
    probability: float
    threshold: float


class Disagreement(BaseModel):
    """How the narrow model (no ECG, no troponin) compares with the embedding model at one moment.

    kind, in precedence order: "narrow_exceeds" (narrow is higher by at least the margin: something other than the ECG
    and troponin may be driving risk), "narrow_only" (narrow flags, embedding does not), "embedding_only" (embedding
    flags, narrow does not: the flag rests on those tests), "none". raises_flag is true for the first two."""
    kind: FlagKind
    embedding_flagged: bool
    narrow_flagged: bool
    delta: float  # narrow probability minus embedding probability
    narrow_exceeds: bool
    raises_flag: bool
    threshold: float
    margin: float


class ModelFlags(Disagreement):
    """A stored disagreement flag (table model_flags): what scoring cached, for consumers such as a reranker."""
    cutoff_hours: float
    embedding_probability: float
    narrow_probability: float
    computed_at: datetime
    stale: bool = False  # the stored thresholds differ from the current configuration; run scripts/recompute_flags.py


class BaselineCutoff(BaseModel):
    hours: float
    found: dict[str, float]  # model -> percent of MIs found in its top 10% of patients, at this cutoff hour


class BaselineBenchmark(BaseModel):
    """Cohort-wide context for the footnote shown under every model comparison: how the trained models compare with the
    unmasked baseline across all patients. This file holds percentages only; each patient's own baseline score is
    stored with the other models' predictions."""
    baseline: str  # e.g. "base-unmasked": the same model trained without masking
    metric: str  # what `found` measures
    patients: int
    mi_cases: int
    by_cutoff: list[BaselineCutoff]


class Outcome(BaseModel):
    """The patient's actual outcome, revealed on request. `had_mi` is null when no label is available."""
    had_mi: bool | None


class ModelScore(BaseModel):
    """A model's full-window risk for one patient: one entry per model in the picker."""
    model: str
    score: float


class Alert(BaseModel):
    """One SMS alert as the alerting rule logged it (docs/api-contract.md)."""

    alert_id: str
    score_before: float | None = None  # previous assessment's score; null when the first assessment triggered
    score_after: float  # score of the assessment that triggered the alert
    score_threshold: float  # threshold in effect when the rule was evaluated
    trigger_title: str  # title of the entry that triggered ("Initial intake" at case creation)
    message: str  # exact SMS text sent (or that would have been sent, when skipped)
    status: Literal["sent", "failed", "skipped"]
    created_at: datetime


class PatientSummary(BaseModel):
    """One row of the patient picker: enough to recognise a patient, not the whole case."""
    case_id: str
    name: str | None = None
    age: int | None = None
    sex: Sex | None = None
    source: str  # "app" for patients created in the UI; otherwise the imported dataset's name
    source_ref: str | None = None  # the dataset's own id for an imported patient
    hospital_num: int | None = None
    summary: str | None = None  # admission reason, or the start of the intake note
    # One entry per model with a stored prediction, in display order (embedding first). A patient the models cannot
    # score yet has the mock assessment's score instead; none until any assessment exists.
    risks: list[ModelScore] = Field(default_factory=list)
    alerted_at: str | None = None  # created_at of the patient's latest SMS alert; null when they have never alerted
    flagged: bool | None = None  # either trained model crossed the review threshold
    embedding_flagged: bool | None = None
    narrow_flagged: bool | None = None
    flag: FlagKind | None = None  # narrow-vs-embedding disagreement at the full window
    # With as_of (the shared clock): True while the clock is still inside the patient's scored window
    # (presentation + 6h) — the waiting queue; False once the window has closed — a recorded patient.
    # None without as_of: no clock, so there is no queue to belong to.
    waiting: bool | None = None
    created_at: datetime
    updated_at: datetime


class PatientList(BaseModel):
    items: list[PatientSummary]
    total: int  # matches for the query, across all pages
    limit: int
    offset: int


class AdmissionWindow(BaseModel):
    case_id: str
    starts_at: datetime
    ends_at: datetime


class SimulationClock(BaseModel):
    starts_at: datetime | None
    ends_at: datetime | None
    admissions: list[AdmissionWindow] = Field(default_factory=list)


class DeleteResult(BaseModel):
    ok: bool


class TranscribeResponse(BaseModel):
    text: str  # transcript of the submitted audio


class VisionResponse(BaseModel):
    text: str  # faithful transcription of the clinically relevant text visible in the image


class TranslateResponse(BaseModel):
    translations: list[str]  # translations[i] corresponds to texts[i]
    model: str  # translate model id, or "identity" when target is "en"


class FactorOverview(BaseModel):
    text: str | None
    factor_keys: list[str]


class BriefResponse(BaseModel):
    """The one-line patient brief for the summary ticker. Canonical English; the client translates for display."""
    text: str


class DescriptionResponse(BaseModel):
    """The one-sentence patient description for the summary bar: age, sex, admission reasons and the
    presenting complaint as natural prose. Canonical English; the client translates for display."""
    text: str


class Citation(BaseModel):
    factor_key: str | None = None  # tracked factor key this passage speaks to, or null for general context
    quote: str  # verbatim excerpt of a retrieved guideline chunk (machine-validated)
    source: str  # corpus file name, e.g. "ccs-secondary-prevention-pathway.md"
    section: str  # guideline section heading, or "page N"
    url: str | None = None  # corpus source URL when the document declares one


class Guidance(BaseModel):
    narrative: str  # guideline context for the clinician; claims carry markers [1]..[n]
    citations: list[Citation]  # citations[i] backs marker [i+1]; quotes verbatim, machine-validated
    model: str  # Command+ chat model id, or "mock" from the frontend mock adapter


# ---------- next steps (contract: GET /cases/{id}/next-steps) ----------

NextStepCategory = Literal["medication", "follow_up", "lifestyle"]
NextStepPriority = Literal["high", "moderate", "routine"]


class NextStep(BaseModel):
    id: str  # stable within the response; keys the clinician's "reviewed" checkbox
    category: NextStepCategory
    priority: NextStepPriority
    action: str  # short imperative, e.g. "Initiate moderate-intensity statin therapy"
    detail: str | None = None  # target / dosing / timing detail
    rationale: str  # short clinician-facing rationale
    factor_key: str | None = None  # tracked risk factor this step speaks to, or null
    citation: Citation | None = None  # machine-validated verbatim guideline excerpt


class NextSteps(BaseModel):
    steps: list[NextStep]  # grouped client-side by category
    model: str  # Command+ chat model id, or "mock" from the frontend mock adapter


class DriverNoteDriver(BaseModel):
    """One top driver of a risk assessment, as scored."""
    model_config = ConfigDict(extra="forbid")

    feature: str  # evidence group (trained models) or factor slug (mock scorer)
    value: float | bool | None = None  # the scored value, when the driver has one
    contribution: float | None = None  # signed, in the assessment's driver unit


class DriverNoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drivers: list[DriverNoteDriver] = Field(min_length=1, max_length=8)
    hours: float | None = Field(default=None, ge=0, le=6)  # the moment; null = the full window
    language: str | None = None  # accepted for compatibility; evidence text preserves recorded values


class DriverNote(BaseModel):
    feature: str  # matches the request's driver feature
    note: str  # recorded evidence for this driver, empty if unavailable


class DriverNoteResponse(BaseModel):
    notes: list[DriverNote]


# ---------- request bodies ----------

class TriageFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    value: str


class TriageAssessmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assessed_at: AwareDatetime
    complaint: str | None = None
    narrative: str | None = None
    medical_history: list[str] = Field(default_factory=list)
    medications: list[str] = Field(default_factory=list)
    allergies: str | None = None
    social_history: str | None = None
    family_history: str | None = None
    other_findings: str | None = None
    systolic_bp: float | None = Field(None, gt=0, allow_inf_nan=False)
    diastolic_bp: float | None = Field(None, gt=0, allow_inf_nan=False)
    heart_rate: float | None = Field(None, gt=0, allow_inf_nan=False)
    respiratory_rate: float | None = Field(None, gt=0, allow_inf_nan=False)
    temperature_c: float | None = Field(None, gt=0, allow_inf_nan=False)
    oxygen_saturation: float | None = Field(None, ge=0, le=100)
    additional_findings: list[TriageFinding] = Field(default_factory=list, max_length=200)
    source_text: str | None = Field(None, max_length=20_000)


class CaseCreate(BaseModel):
    name: str | None = None
    age: int | None = Field(None, ge=0, le=130)
    sex: Sex | None = None
    intake_note: str
    triage: TriageAssessmentInput | None = None


class EntryCreate(BaseModel):
    type: Literal["visit", "lab", "diagnostic", "other"]
    title: str
    content: str
    # When the documented event happened (a document's own time). Defaults to now. A chart whose record is in the past
    # must not have its notes stamped with the wall clock: that would stretch the shared timeline to today.
    occurred_at: datetime | None = None
    triage: TriageAssessmentInput | None = None


class TranslateRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=50)
    target_language: str  # ISO-639-1 code; validated by the endpoint regex

    @field_validator("texts")
    @classmethod
    def _texts_not_blank(cls, texts: list[str]) -> list[str]:
        if any(not text.strip() for text in texts):
            raise ValueError("texts must be non-empty strings")
        return texts


# ---------- extraction (agent output; not part of the HTTP contract) ----------

class ExtractedFactor(BaseModel):
    key: FactorKey
    present: bool
    value: str | None = None
    quote: str | None = None


class Extraction(BaseModel):
    name: str | None = None
    age: int | None = None
    sex: Sex | None = None
    language: str | None = None  # ISO-639-1 of the note's language, null if unknown
    risk_factors: list[ExtractedFactor]


# --- Structured intake parsing (contract: POST /intake-parse) -----------------
# Free-text admission note → typed fields for the intake form. The sections
# through family history become structured fields; everything else (vitals,
# labs, ECG, exam) returns verbatim as remaining_text.


class IntakeParseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, text: str) -> str:
        if not text.strip():
            raise ValueError("text must not be blank")
        return text


class IntakeParse(BaseModel):
    # Note: keep the schema constraint-free — Cohere's response_format
    # validation rejects minimum/maximum on integer fields.
    name: str | None = None  # from e.g. "Patient: Mr. Shah"; null if unknown
    age: int | None = None
    sex: Sex | None = None
    reason: str | None = None
    presenting_illness: str | None = None
    medical_history: list[str] = Field(default_factory=list)
    medications: list[str] = Field(default_factory=list)
    allergies: str | None = None
    social_history: str | None = None
    family_history: str | None = None
    # Always present (possibly empty): keeps the JSON schema's required-fields
    # constraint satisfied and signals "nothing left over" explicitly.
    remaining_text: str


class TriageChartMatch(BaseModel):
    case_id: str
    name: str
    age: int | None
    sex: Sex | None


class TriageIntakeParse(IntakeParse):
    # The draft's local time requires review before conversion to UTC.
    assessed_at_local: str | None = None
    systolic_bp: float | None = None
    diastolic_bp: float | None = None
    heart_rate: float | None = None
    respiratory_rate: float | None = None
    temperature_c: float | None = None
    oxygen_saturation: float | None = None
    additional_findings: list[TriageFinding] = Field(default_factory=list)


class TriageDraft(BaseModel):
    source_text: str
    intake: TriageIntakeParse | None = None
    matches: list[TriageChartMatch]


# --- Structured follow-up entry parsing (contract: POST /entry-parse) ---------
# A pasted/dictated follow-up note (visit / lab / diagnostic) → the same
# history sections as intake (pre-filled and editable in the modal) plus the
# structured measurements an ED note adds: vital signs, lab results, ECG.


class EntryParseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, text: str) -> str:
        if not text.strip():
            raise ValueError("text must not be blank")
        return text


class EntryVitals(BaseModel):
    # Required-nullable so the JSON schema keeps a required field per object.
    blood_pressure: str | None
    heart_rate: str | None
    respiratory_rate: str | None
    temperature: str | None
    spo2: str | None


class EntryParse(BaseModel):
    reason: str | None
    presenting_illness: str | None
    medical_history: list[str]
    medications: list[str]
    allergies: str | None
    social_history: str | None
    family_history: str | None
    vitals: EntryVitals
    lab_results: list[str]
    ecg_findings: str | None
    physical_exam: str | None
    imaging_findings: str | None
    # Always present (possibly empty): everything that fits no field above.
    remaining_text: str
