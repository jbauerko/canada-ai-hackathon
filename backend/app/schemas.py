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
    ci_lower: float
    ci_upper: float
    drivers: list[Driver]
    imputed_fields: list[str]
    model: str = "mock"
    assessed_at: datetime


class PatientCase(BaseModel):
    case_id: str
    profile: PatientProfile
    risk_factors: list[RiskFactor]
    entries: list[Entry]
    risk: RiskAssessment | None = None


class TranscribeResponse(BaseModel):
    text: str  # transcript of the submitted audio


class TranslateResponse(BaseModel):
    translations: list[str]  # translations[i] corresponds to texts[i]
    model: str  # translate model id, or "identity" when target is "en"


# ---------- request bodies ----------

class CaseCreate(BaseModel):
    name: str | None = None
    age: int | None = None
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
