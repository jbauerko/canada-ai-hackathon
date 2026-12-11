"""Cohere agent: structured extraction calls per submitted note.

Forces JSON-schema output from the fast chat model, so the note's risk
factors arrive as typed Extraction data with verbatim provenance quotes.
A second call (extract_observations) pulls vitals, labs, ECG findings and
symptoms; its output is validated deterministically against the note and
the observation catalogue before anything reaches the model.
"""
from __future__ import annotations

import logging
import time

import cohere
from cohere.errors import TooManyRequestsError
from pydantic import BaseModel, ValidationError

from . import config
from . import observations as obs_catalogue
from .schemas import Extraction, Observation, ObservationExtraction, utcnow

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
FIRST_RETRY_DELAY = 2.0  # seconds; doubles per attempt

SYSTEM_PROMPT = """You extract structured clinical facts from a single clinician note.
Respond with a JSON object matching the given schema, nothing else.
Rules:
- Report every tracked risk-factor key from the schema, in that order.
- Set present=true ONLY when the note explicitly supports the factor, and set
  quote to a verbatim substring copied exactly from the note. Set value to a
  short normalized summary (e.g. "type 2 diabetes, HbA1c 8.9%").
- If the note explicitly denies a factor, or reports a normal result that rules
  it out (e.g. a normal creatinine rules out chronic kidney disease), set
  present=false and quote the denial or the normal result.
- If the note does not mention a factor, set present=false with null value/quote.
- age_over_65: present=true only when the note states an age over 65; quote the age text.
- Fill name, age (in years), and sex ("male"/"female") only when the note states them; otherwise null.
- The note may be written in any language; extract from it regardless.
- quote is copied verbatim from the note, in the note's original language.
- value summaries are always written in English.
- Set language to the note's ISO-639-1 code ("en" for an English note; null
  only when the language is undetectable)."""


OBSERVATION_PROMPT = f"""You extract measured clinical observations from a single clinician note.
Respond with a JSON object matching the given schema, nothing else.

Tracked observation keys:
{obs_catalogue.prompt_catalogue()}

Rules:
- One record per measured value. Serial measurements of the same test (e.g. an
  initial and a repeat troponin) are separate records.
- Number keys: set value to the number exactly as written in the note and unit
  to the unit exactly as written. Never convert units, round, or compute values.
- A blood pressure like 148/92 gives two records (systolic_bp 148 and
  diastolic_bp 92) sharing the same quote.
- Finding/symptom keys: present=true when the note reports it, present=false
  when the note explicitly denies or rules it out (e.g. "No ST-segment
  elevation", "denies chest pain"). Omit keys the note does not mention.
- quote: a verbatim substring copied exactly from the note that contains the
  value or finding.
- time_hours: hours after presentation when the note states timing (initial or
  admission values = 0, "repeat at 3 hours" = 3); otherwise null.
- Skip historical baselines, reference ranges, and ranges of values (e.g.
  "baseline creatinine 160-180"): only current single measurements count.
- The note may be in any language; quotes stay in the note's language."""


def extract(note: str) -> Extraction:
    """Run one extraction call over the note and return the typed result."""
    response = _chat(note, SYSTEM_PROMPT, Extraction)
    text, thinking = _text_and_thinking(response)
    logger.debug("extraction thinking trace: %s", thinking)  # reasoning-trace UI later
    return Extraction.model_validate_json(text)


def extract_observations(note: str, entry_id: str) -> list[Observation]:
    """Extract vitals/labs/ECG/symptoms, then keep only validated records."""
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        response = _chat(note, OBSERVATION_PROMPT, ObservationExtraction)
        text, _ = _text_and_thinking(response)
        try:
            extraction = ObservationExtraction.model_validate_json(text)
            break
        except ValidationError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Malformed observation output (attempt %d); retrying", attempt + 1)
            time.sleep(delay)
            delay *= 2
    return validate_observations(note, extraction, entry_id)


def validate_observations(
    note: str, extraction: ObservationExtraction, entry_id: str
) -> list[Observation]:
    """Deterministic gate between the LLM and the model: verbatim quote,
    number present in the quote, unit convertible, value plausible."""
    kept: list[Observation] = []
    now = utcnow()
    for rec in extraction.observations:
        defn = obs_catalogue.BY_KEY[rec.key]
        if not obs_catalogue.quote_in_note(rec.quote, note):
            logger.info("Dropping %s: quote not verbatim in note: %r", rec.key, rec.quote[:80])
            continue
        if defn.kind == "boolean":
            if rec.present is None:
                logger.info("Dropping %s: finding without present flag", rec.key)
                continue
            value: bool | float = rec.present
        else:
            if rec.value is None:
                logger.info("Dropping %s: number without value", rec.key)
                continue
            if not obs_catalogue.number_in_quote(rec.value, rec.quote):
                logger.info("Dropping %s=%s: number not in quote %r", rec.key, rec.value, rec.quote[:80])
                continue
            converted = obs_catalogue.to_canonical(defn, rec.value, rec.unit)
            if converted is None:
                logger.info("Dropping %s=%s %s: unit/range check failed", rec.key, rec.value, rec.unit)
                continue
            value = round(converted, 4)
        kept.append(Observation(
            key=defn.key, label=defn.label, group=defn.group, unit=defn.unit,
            value=value, quote=rec.quote, entry_id=entry_id,
            time_hours=rec.time_hours, recorded_at=now,
        ))
    return kept


def _chat(note: str, system_prompt: str, schema: type[BaseModel]) -> cohere.V2ChatResponse:
    client = cohere.ClientV2()  # CO_API_KEY comes from the env loaded by config
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f'Clinical note:\n"""\n{note}\n"""'},
    ]
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        try:
            return client.chat(
                model=config.FAST_CHAT_MODEL,
                messages=messages,
                response_format={
                    "type": "json_object",
                    "json_schema": schema.model_json_schema(),
                },
                temperature=0.0,
            )
        except TooManyRequestsError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Cohere rate-limited; retrying in %.0fs", delay)
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


def _text_and_thinking(response: cohere.V2ChatResponse) -> tuple[str, str]:
    """The fast model emits thinking content blocks before the text block,
    so filter by block type instead of assuming an order."""
    blocks = response.message.content
    text = "".join(getattr(b, "text", "") for b in blocks if b.type == "text")
    thinking = "".join(
        getattr(b, "thinking", "") for b in blocks if b.type == "thinking"
    )
    return text, thinking
