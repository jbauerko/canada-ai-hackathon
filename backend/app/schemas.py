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
    ci_lower: float | None = None  # null when the model gives a point probability only
    ci_upper: float | None = None
    drivers: list[Driver]
    # "log_odds" for the mock scorer; "probability_points" for the trained models (contributions sum to
    # score minus baseline, in percentage points)
    driver_unit: Literal["log_odds", "probability_points"] = "log_odds"
    imputed_fields: list[str]
    model: str = "mock"
    assessed_at: datetime
    # model feature name -> English display label (covers drivers and
    # imputed_fields; the frontend's localized slug maps take precedence)
    feature_labels: dict[str, str] = Field(default_factory=dict)
    threshold: float | None = None  # model's screening threshold, if exported
    # Second Look model extras (empty for manifest models):
    baseline: float | None = None  # model's average-patient probability (SHAP base)
    driver_groups: dict[str, float] = Field(default_factory=dict)  # group -> probability points
    trajectory: list["TrajectoryPoint"] = Field(default_factory=list)  # score as of hour h
    as_of_hours: float | None = None  # cutoff the headline score is computed at
    notes: list[str] = Field(default_factory=list)  # degraded-mode caveats (e.g. no BGE)


class TrajectoryPoint(BaseModel):
    hours: float  # hours after presentation
    score: float  # calibrated probability with the evidence available by then


RiskAssessment.model_rebuild()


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


# ---------- encounter data in the Stage 1 model's own vocabularies ----------
# Values are spelled exactly as in the GEMINI-Vital tables the model was
# trained on (backend/model/models/*/manifest.json "vocab").

ComorbidityCategory = Literal[
    "AIDS/HIV", "Cerebrovascular disease", "Chronic kidney disease",
    "Chronic pulmonary disease, including COPD", "Congestive heart failure", "Dementia",
    "Diabetes", "Hemiplegia or paraplegia", "Malignancy", "Mild liver disease",
    "Moderate or severe liver disease", "Peptic ulcer disease", "Peripheral vascular disease",
    "Rheumatic/connective-tissue disease",
]
AdmissionReason = Literal[
    "Abdominal pain", "Chest discomfort", "Chills", "Cough", "Diarrhea", "Fatigue or weakness",
    "Feeling feverish", "Heartburn", "Leg swelling", "Lightheadedness", "Nausea", "Palpitations",
    "Reduced exercise tolerance", "Reduced urine output", "Shortness of breath", "Sweating",
    "Vomiting",
]
EcgRhythm = Literal["Atrial fibrillation", "Normal sinus", "Sinus bradycardia", "Sinus tachycardia"]
EcgSt = Literal["Depression", "Elevation", "Normal"]
EcgT = Literal["Inverted", "Nonspecific abnormality", "Normal", "Peaked"]
EcgQ = Literal["Normal", "Pathological"]
EcgRegion = Literal["Anterior", "Diffuse", "Inferior", "Lateral", "None"]
EcgConduction = Literal["LBBB", "None", "RBBB"]
ImagingModality = Literal["CT", "Echocardiography", "MRI", "Ultrasound", "X-ray"]


class CodedItem(BaseModel):
    value: str  # vocabulary value (comorbidity category / admission reason / modality)
    quote: str  # verbatim evidence
    entry_id: str
    time_hours: float | None = None  # imaging order time, when stated


class EcgReading(BaseModel):
    time_hours: float | None = None
    rhythm: EcgRhythm | None = None
    st_segment: EcgSt | None = None
    t_wave: EcgT | None = None
    q_wave: EcgQ | None = None
    affected_region: EcgRegion | None = None
    conduction_abnormality: EcgConduction | None = None
    quote: str
    entry_id: str


class ComplaintText(BaseModel):
    text: str  # verbatim presenting-complaint excerpt
    entry_id: str


class Encounter(BaseModel):
    complaints: list[ComplaintText] = Field(default_factory=list)
    comorbidities: list[CodedItem] = Field(default_factory=list)
    admission_reasons: list[CodedItem] = Field(default_factory=list)
    ecgs: list[EcgReading] = Field(default_factory=list)
    imaging: list[CodedItem] = Field(default_factory=list)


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
    observations: list[Observation] = Field(default_factory=list)  # oldest first
    encounter: Encounter = Field(default_factory=Encounter)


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


class WhatIfObservation(BaseModel):
    key: str  # observation catalogue key, e.g. "hs_troponin_i"
    value: bool | float  # canonical units (catalogue); bool for findings
    time_hours: float | None = None  # hours after presentation (result time for labs)

    @field_validator("key")
    @classmethod
    def _known(cls, key: str) -> str:
        if key not in OBSERVATION_KEYS:
            raise ValueError(f"unknown observation key {key!r}")
        return key


class WhatIfEcg(BaseModel):
    time_hours: float | None = None
    rhythm: str | None = None
    st_segment: str | None = None
    t_wave: str | None = None
    q_wave: str | None = None
    affected_region: str | None = None
    conduction_abnormality: str | None = None


class WhatIfRequest(BaseModel):
    """Hypothetical evidence added to a copy of the case (the case is unchanged)."""
    observations: list[WhatIfObservation] = Field(default_factory=list)
    ecg: WhatIfEcg | None = None
    as_of_hours: float | None = None  # score as of this hour (Second Look model)
    # manifest models only: model feature name -> raw value; null forces "unknown"
    overrides: dict[str, float | None] = Field(default_factory=dict)


class CopilotTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class CopilotRequest(BaseModel):
    messages: list[CopilotTurn] = Field(min_length=1, max_length=40)  # oldest first; last = user


class CopilotStep(BaseModel):
    tool: str
    arguments: dict
    summary: str  # one-line description for the agent-trace UI
    plan: str | None = None  # the model's stated plan before calling tools


class CopilotSource(BaseModel):
    id: str
    kind: Literal["guideline", "tool"]
    source: str | None = None  # guideline file name
    section: str | None = None
    url: str | None = None
    excerpt: str | None = None  # guideline passage text (verbatim)


class CopilotCitation(BaseModel):
    start: int  # character span of the answer this citation backs
    end: int
    text: str
    sources: list[CopilotSource]


class CopilotReply(BaseModel):
    answer: str
    citations: list[CopilotCitation]
    steps: list[CopilotStep]
    model: str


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


# ---------- encounter extraction (agent output; not part of the HTTP contract) ----------

class _QuotedComorbidity(BaseModel):
    category: ComorbidityCategory
    quote: str


class _QuotedReason(BaseModel):
    reason: AdmissionReason
    quote: str


class _QuotedImaging(BaseModel):
    modality: ImagingModality
    time_hours: float | None = None
    quote: str


class _ExtractedEcg(BaseModel):
    time_hours: float | None = None
    rhythm: EcgRhythm | None = None
    st_segment: EcgSt | None = None
    t_wave: EcgT | None = None
    q_wave: EcgQ | None = None
    affected_region: EcgRegion | None = None
    conduction_abnormality: EcgConduction | None = None
    quote: str


class EncounterExtraction(BaseModel):
    complaint_text: str | None = None
    comorbidities: list[_QuotedComorbidity]
    admission_reasons: list[_QuotedReason]
    ecgs: list[_ExtractedEcg]
    imaging: list[_QuotedImaging]
