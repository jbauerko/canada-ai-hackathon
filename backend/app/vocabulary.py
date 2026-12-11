"""Map a triage form's free text onto the model's closed vocabularies (admission reasons, comorbidities).

The trained models read admission reasons and comorbidities as fixed categories (`hdn_schema`). A triage form
records them as free text: "SOB and diaphoresis since 06:00", "Type 2 diabetes mellitus (HbA1c 8.1%)",
"CKD stage 3a", "PAD". Exact string matching (the previous behaviour, still applied first) maps none of those,
so the model scored an app-created patient as if they had no complaint category and no comorbidities.

One Cohere structured call maps what exact matching missed. The response schema is enum-constrained, so the
model can only answer with a vocabulary value; and every mapping is checked before it is used:
- an admission reason must quote its evidence verbatim from the complaint or narrative;
- a comorbidity must name the history item it came from, exactly as listed.
Anything that fails a check is dropped. If Cohere is unavailable the exact matches are used alone (the record
is still written; it is just as sparse as before).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from cohere_kit.extract import extract
from cohere_kit.grounding import find_span

from . import config
from .hdn_schema import ADMISSION_REASONS, COMORBIDITIES
from .schemas import TriageAssessmentInput

logger = logging.getLogger(__name__)

Reason = Literal[ADMISSION_REASONS]  # type: ignore[valid-type]
Comorbidity = Literal[COMORBIDITIES]  # type: ignore[valid-type]

_REASON_SYNONYMS = {"chest pain": "Chest discomfort"}
_CONDITION_SYNONYMS = {"type 1 diabetes": "Diabetes", "type 2 diabetes": "Diabetes",
                       "copd": "Chronic pulmonary disease, including COPD"}

SYSTEM_PROMPT = f"""You map an emergency-department triage record onto two fixed category lists used by a
statistical model. Respond with a JSON object matching the schema, nothing else.

admission_reasons: every category below that the presenting complaint or narrative clearly describes as a
current symptom. Synonyms count ("SOB", "dyspnea" -> Shortness of breath; "diaphoresis" -> Sweating;
"chest pressure" -> Chest discomfort; "presyncope", "dizzy" -> Lightheadedness). A symptom the record denies
("denies chest pain") is NOT a reason. For each, set evidence to one short phrase copied exactly from the record.
Categories: {"; ".join(ADMISSION_REASONS)}.

conditions: one entry per past-medical-history item, in the order given, with item copied exactly. Set category
to the comorbidity it clearly denotes, or null when it denotes none of them. Hypertension, dyslipidemia, coronary
artery disease, prior myocardial infarction, atrial fibrillation, obesity and smoking have no category: null.
Use clinical meaning: any diabetes type -> Diabetes; CKD of any stage -> Chronic kidney disease; PAD or
claudication -> Peripheral vascular disease; stroke or TIA -> Cerebrovascular disease; heart failure of any
type -> Congestive heart failure; COPD, asthma -> Chronic pulmonary disease, including COPD; cancer ->
Malignancy. Never infer a condition from a medication. Categories: {"; ".join(COMORBIDITIES)}."""


class _ReasonMatch(BaseModel):
    reason: Reason
    evidence: str


class _ConditionMatch(BaseModel):
    item: str
    category: Comorbidity | None


class _Mapping(BaseModel):
    admission_reasons: list[_ReasonMatch]
    conditions: list[_ConditionMatch]


@dataclass
class TriageCategories:
    admission_reasons: list[str] = field(default_factory=list)
    comorbidities: list[str] = field(default_factory=list)
    mapped_by: Literal["exact", "cohere"] = "exact"


def _key(text: str | None) -> str:
    return (text or "").strip().casefold()


def exact(assessment: TriageAssessmentInput) -> TriageCategories:
    """Exact vocabulary matches and explicit synonyms only (no model call)."""
    reasons = {_key(reason): reason for reason in ADMISSION_REASONS} | _REASON_SYNONYMS
    conditions = {_key(condition): condition for condition in COMORBIDITIES} | _CONDITION_SYNONYMS
    reason = reasons.get(_key(assessment.complaint))
    return TriageCategories(
        admission_reasons=[reason] if reason else [],
        comorbidities=sorted({conditions[_key(item)] for item in assessment.medical_history if _key(item) in conditions}),
    )


def _needs_model(assessment: TriageAssessmentInput, found: TriageCategories) -> bool:
    conditions = {_key(condition) for condition in COMORBIDITIES} | set(_CONDITION_SYNONYMS)
    unmatched_history = any(_key(item) not in conditions for item in assessment.medical_history if item.strip())
    unmatched_complaint = bool((assessment.complaint or assessment.narrative or "").strip()) and not found.admission_reasons
    return unmatched_history or unmatched_complaint or bool((assessment.narrative or "").strip())


def _message(assessment: TriageAssessmentInput) -> str:
    history = "\n".join(f"- {item}" for item in assessment.medical_history if item.strip()) or "(none listed)"
    return (f"Presenting complaint: {assessment.complaint or '(not recorded)'}\n"
            f"Narrative: {assessment.narrative or '(not recorded)'}\n"
            f"Past medical history items:\n{history}")


_WORD = re.compile(r"\w+")


def _supported(evidence: str, source_text: str) -> bool:
    """The evidence is a verbatim phrase of the record, or (when the model joined two phrases) every one of its
    words is in the record. The evidence is only a check here; it is never stored or shown."""
    if find_span(evidence, source_text) is not None:
        return True
    words = set(_WORD.findall(evidence.casefold()))
    return bool(words) and words <= set(_WORD.findall(source_text.casefold()))


def map_categories(assessment: TriageAssessmentInput) -> TriageCategories:
    """Exact matches, plus Cohere's grounded mappings for what exact matching missed."""
    found = exact(assessment)
    if not _needs_model(assessment, found):
        return found
    try:
        mapping = extract(_message(assessment), _Mapping, model=config.FAST_CHAT_MODEL, system=SYSTEM_PROMPT,
                          operation="triage vocabulary mapping")
    except Exception as exc:  # optional enrichment: never block saving the triage record
        logger.warning("Triage vocabulary mapping unavailable (%s); using exact matches only", type(exc).__name__)
        return found

    source_text = "\n".join(value for value in (assessment.complaint, assessment.narrative) if value)
    reasons = set(found.admission_reasons)
    for match in mapping.admission_reasons:
        if _supported(match.evidence, source_text):
            reasons.add(match.reason)
        else:
            logger.info("Dropped admission reason %r: evidence not in the record", match.reason)
    listed = {_key(item) for item in assessment.medical_history}
    comorbidities = set(found.comorbidities)
    for match in mapping.conditions:
        if match.category is None:
            continue
        if _key(match.item) in listed:
            comorbidities.add(match.category)
        else:
            logger.info("Dropped comorbidity %r: item %r is not in the history list", match.category, match.item)
    return TriageCategories(admission_reasons=sorted(reasons), comorbidities=sorted(comorbidities), mapped_by="cohere")
