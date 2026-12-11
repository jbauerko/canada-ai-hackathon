"""Cohere agent: one structured extraction call per submitted note.

Forces JSON-schema output from the fast chat model, so the note's risk
factors arrive as typed Extraction data with verbatim provenance quotes.
"""
from __future__ import annotations

import logging

from cohere_kit.extract import extract as extract_structured
from cohere_kit.grounding import find_span

from . import config
from .schemas import ExtractedFactor, Extraction

logger = logging.getLogger(__name__)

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
- hyperlipidemia includes dyslipidemia, hypercholesterolemia and "high cholesterol"; hypertension includes "HTN";
  ckd includes chronic kidney disease of any stage and "CKD".
- smoking: present=true for current or former tobacco smoking (say which in value, with pack-years if given);
  present=false with the quote only when the note says the patient never smoked.
- alcohol_use: present=true only for heavy or harmful drinking (e.g. daily heavy use, binge drinking, alcohol
  use disorder). Occasional, rare, social or no drinking is present=false, quoting that statement.
- Fill name, age (in years), and sex ("male"/"female") only when the note states them; otherwise null.
- The note may be written in any language; extract from it regardless.
- quote is copied verbatim from the note, in the note's original language.
- value summaries are always written in English.
- Set language to the note's ISO-639-1 code ("en" for an English note; null
  only when the language is undetectable)."""


def extract(note: str) -> Extraction:
    raw = extract_structured(note, Extraction, model=config.FAST_CHAT_MODEL,
                             system=SYSTEM_PROMPT, operation="risk-factor extraction")
    return ground(raw, note)


def ground(extraction: Extraction, note: str) -> Extraction:
    """Keep a factor's quote only when it is found in the note, replaced by the note's own span.

    The store treats a quote as evidence (a positive needs one; a negative with one overwrites), so an
    ungrounded quote must not survive: its factor falls back to "not mentioned in this note". Duplicate keys
    keep the first grounded record."""
    grounded: dict[str, ExtractedFactor] = {}
    dropped = []
    for factor in extraction.risk_factors:
        span = find_span(factor.quote, note)
        if factor.quote is not None and span is None:
            if factor.quote.strip():
                dropped.append(factor.key)
            factor = factor.model_copy(update={"present": False, "value": None, "quote": None})
        elif span is not None:
            factor = factor.model_copy(update={"quote": span})
        existing = grounded.get(factor.key)
        if existing is None or (existing.quote is None and factor.quote is not None):
            grounded[factor.key] = factor
    if dropped:
        logger.warning("Risk-factor extraction: dropped %d quote(s) not found in the note: %s",
                       len(dropped), ", ".join(dropped))
    return extraction.model_copy(update={"risk_factors": list(grounded.values())})
