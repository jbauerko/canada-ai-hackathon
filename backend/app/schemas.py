"""Pydantic contracts matching docs/api-contract.md, plus the structured
extraction shape the Cohere agent forces via JSON-schema output."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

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


class Entry(BaseModel):
    entry_id: str
    type: EntryType
    title: str
    content: str
    language: str | None = None  # ISO-639-1 of the note's detected language
    created_at: datetime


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


class PatientCase(BaseModel):
    case_id: str
    profile: PatientProfile
    risk_factors: list[RiskFactor]
    entries: list[Entry]
    risk: RiskAssessment | None = None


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
    risk_score: float | None = None  # latest assessment, null until one exists
    risk_model: str | None = None
    created_at: datetime
    updated_at: datetime


class PatientList(BaseModel):
    items: list[PatientSummary]
    total: int  # matches for the query, across all pages
    limit: int
    offset: int


class DeleteResult(BaseModel):
    ok: bool


class TranscribeResponse(BaseModel):
    text: str  # transcript of the submitted audio


class VisionResponse(BaseModel):
    text: str  # faithful transcription of the clinically relevant text visible in the image


class TranslateResponse(BaseModel):
    translations: list[str]  # translations[i] corresponds to texts[i]
    model: str  # translate model id, or "identity" when target is "en"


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


# ---------- request bodies ----------

class CaseCreate(BaseModel):
    name: str | None = None
    age: int | None = Field(None, ge=0, le=130)
    sex: Sex | None = None
    intake_note: str


class EntryCreate(BaseModel):
    type: Literal["visit", "lab", "diagnostic"]
    title: str
    content: str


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
    # Always present (possibly empty): everything that fits no field above.
    remaining_text: str
