"""Cohere-written one-sentence patient description for the summary bar.

The bar used to repeat the chart below it — confidence, driver findings, documented factors.
It now shows one natural sentence built from exactly what the clinician asked to keep: age, sex,
admission reasons and the presenting complaint. Like the brief layer, this is a closed-world text:
the model receives only those four inputs, and the reply is machine-checked before it reaches the
client — it must not name any tracked condition the patient does not have on record, and every
numeral must appear in the input. A reply that fails either check is a hallucination and raises —
it is never served. The result is cached per inputs in the patient database (persisted_context),
so reopening a patient is instant.
"""
from __future__ import annotations

from hashlib import sha256
import json
from typing import TYPE_CHECKING

from cohere_kit.extract import extract
from pydantic import BaseModel

from . import config
from .optional_context import persisted_context
from .patient_brief import age_sex_phrase, undocumented_mentions, unbacked_numbers
from .schemas import DescriptionResponse

if TYPE_CHECKING:  # the case type without importing the store at module load
    from .schemas import PatientCase

MAX_WORDS = 30

SYSTEM_PROMPT = """You write the one-line patient description for the top of a clinician's chart.
You receive the patient's age, sex, the admission reasons (vocabulary terms mapped from the triage
note) and the presenting complaint as written on the record.
Write ONE plain sentence, at most {words} words, that opens with the age and sex (for example
"68-year-old man") and then tells why the patient came in, in natural clinical prose.
Rules:
- Tell the presenting complaint's story once. The admission reasons usually name findings the
complaint already describes — never say the same thing twice; an admission reason earns a
place only when the complaint does not already cover it.
- Use ONLY the information given. Never add, infer or hint at any symptom, condition, habit,
medication, test or history that is not in the input.
- Keep every recorded detail truthful; never alter or invent numbers.
- No advice, no management steps, no mention of risk scores or models, no citations.
- Plain text only — no lists, no quotation marks.
Respond with a JSON object matching the given schema, nothing else.""".format(words=MAX_WORDS)

# The prompt is part of the cache identity in effect: an edited prompt regenerates every persisted
# description instead of serving the text the old prompt wrote.
PROMPT_VERSION = sha256(SYSTEM_PROMPT.encode()).hexdigest()[:8]


class _Description(BaseModel):
    text: str


# The fast model reasons before answering and its thinking counts against max_tokens; bound it like
# the brief layer does, and leave the answer its own room.
THINKING_BUDGET = 512
MAX_TOKENS = 2048


def _chat(payload: dict) -> _Description:
    return extract(json.dumps(payload), _Description, model=config.FAST_CHAT_MODEL,
                   system=SYSTEM_PROMPT, operation="patient description", max_tokens=MAX_TOKENS,
                   thinking={"type": "enabled", "token_budget": THINKING_BUDGET})


def give(case: "PatientCase", admission_reasons: list[str], store=None) -> DescriptionResponse:
    """The patient as one sentence. Returns canonical English; the client translates for display.

    Raises ValueError when the machine check catches a hallucination — a bad reply is a failure,
    never a silently swapped one."""
    complaint = (case.presenting_complaint or "").strip()
    payload = {
        "age": case.profile.age, "sex": case.profile.sex,
        "admission_reasons": list(admission_reasons), "presenting_complaint": complaint or None,
    }
    if not admission_reasons and not complaint:
        # Nothing to describe beyond demographics; deterministic, no model call needed.
        return DescriptionResponse(text=f"{age_sex_phrase(case.profile.age, case.profile.sex)}.")
    present = {factor.key for factor in case.risk_factors if factor.present}
    identity = [case.case_id, config.FAST_CHAT_MODEL, PROMPT_VERSION, payload, sorted(present)]
    return persisted_context(store, case.case_id, "description", identity, DescriptionResponse,
                             lambda: _generate(payload, present))


def _generate(payload: dict, present: set[str]) -> DescriptionResponse:
    description = _chat(payload).text.strip()
    if not description:
        raise ValueError("empty description")
    allowed_text = json.dumps(payload, ensure_ascii=False)
    mentioned = undocumented_mentions(description, present, allowed_text)
    if mentioned:
        raise ValueError(f"description mentions undocumented factors: {', '.join(mentioned)}")
    invented = unbacked_numbers(description, allowed_text)
    if invented:
        raise ValueError(f"description invents numbers absent from the record: {', '.join(invented)}")
    return DescriptionResponse(text=description)
