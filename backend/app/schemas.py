"""Pydantic contracts matching docs/api-contract.md, plus the structured
extraction shape the Cohere agent forces via JSON-schema output."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .observations import OBSERVATION_KEYS, ObservationGroup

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
    "peripheral_arterial_disease": "Peripheral arterial disease",
    "heart_failure": "Heart failure",
    "prior_stroke": "Prior stroke or TIA",
    "prior_revascularization": "Prior PCI or CABG",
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
    # model feature name -> English display label (covers drivers and
    # imputed_fields; the frontend's localized slug maps take precedence)
    feature_labels: dict[str, str] = Field(default_factory=dict)
    threshold: float | None = None  # model's screening threshold, if exported


class Observation(BaseModel):
    """One validated measurement or finding, in canonical (SI) units."""
    key: str  # catalogue key (app/observations.py), e.g. "hs_troponin_i"
    label: str
    group: ObservationGroup
    unit: str | None  # canonical unit; None for boolean findings
    value: bool | float  # bool for ECG findings/symptoms, float otherwise
    quote: str  # verbatim evidence from the note (validated)
    entry_id: str  # the entry whose note it came from
    time_hours: float | None = None  # hours after presentation, when stated
    recorded_at: datetime


class PatientCase(BaseModel):
    case_id: str
    profile: PatientProfile
    risk_factors: list[RiskFactor]
    entries: list[Entry]
    risk: RiskAssessment | None = None
    observations: list[Observation] = Field(default_factory=list)  # oldest first


class MissingInput(BaseModel):
    """An unknown model input and how much knowing it could move the score."""
    source: str  # e.g. "obs.hs_troponin_i", "factor.smoking", "profile.age"
    label: str
    group: str  # vital | lab | ecg | symptom | history | demographic
    features: list[str]  # model features fed by this source
    score_low: float  # lowest score over the input's plausible range
    score_high: float  # highest score over the input's plausible range
    swing: float  # score_high - score_low


class ModelFeature(BaseModel):
    name: str
    label: str
    source: str
    agg: str


class ModelInfo(BaseModel):
    name: str
    format: str
    is_mock: bool
    description: str | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    threshold: float | None = None
    calibration: str | None = None
    manifest_path: str
    features: list[ModelFeature]


class TranscribeResponse(BaseModel):
    text: str  # transcript of the submitted audio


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
    model: str  # Command+ chat model id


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


class WhatIfRequest(BaseModel):
    # model feature name -> raw (pre-transform) value; null forces "unknown"
    overrides: dict[str, float | None] = Field(default_factory=dict)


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


# ---------- guidance (agent output; not part of the HTTP contract) ----------

class CitationDraft(BaseModel):
    factor_key: str | None = None
    quote: str
    source: str
    section: str

    @field_validator("factor_key")
    @classmethod
    def _tracked_key_or_none(cls, factor_key: str | None) -> str | None:
        # An untracked key degrades to general context rather than failing
        # the whole draft; the quote itself is validated against the corpus.
        return factor_key if factor_key in RISK_FACTOR_LABELS else None


class GuidanceDraft(BaseModel):
    narrative: str  # claims carry markers [1]..[n]
    citations: list[CitationDraft]  # citations[i] backs marker [i+1]

# ---------- observation extraction (agent output; not part of the HTTP contract) ----------

ObservationKey = Literal[OBSERVATION_KEYS]  # type: ignore[valid-type]


class ExtractedObservation(BaseModel):
    key: ObservationKey
    value: float | None = None  # numeric result exactly as written (number kinds)
    present: bool | None = None  # finding/symptom: true found, false explicitly absent
    unit: str | None = None  # unit exactly as written in the note
    time_hours: float | None = None  # hours after presentation (0 = initial), if stated
    quote: str  # verbatim substring of the note containing the value/finding


class ObservationExtraction(BaseModel):
    observations: list[ExtractedObservation]
