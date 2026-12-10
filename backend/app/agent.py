"""Cohere agent: one structured extraction call per submitted note.

Forces JSON-schema output from the fast chat model, so the note's risk
factors arrive as typed Extraction data with verbatim provenance quotes.
"""
from __future__ import annotations

import logging
import time

import cohere
from cohere.errors import TooManyRequestsError

from . import config
from .schemas import Extraction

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


def extract(note: str) -> Extraction:
    """Run one extraction call over the note and return the typed result."""
    response = _chat(note)
    text, thinking = _text_and_thinking(response)
    logger.debug("extraction thinking trace: %s", thinking)  # reasoning-trace UI later
    return Extraction.model_validate_json(text)


def _chat(note: str) -> cohere.V2ChatResponse:
    client = cohere.ClientV2()  # CO_API_KEY comes from the env loaded by config
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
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
                    "json_schema": Extraction.model_json_schema(),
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
