"""Structured intake parsing: one chat call per submitted note text.

Free-text admission note (pasted or dictated) → typed intake fields through
family history; vital signs, physical exam, labs, ECG and imaging return
verbatim as remaining_text so the frontend can show them in the free-text
box. Both halves end up in the case's intake_note (and the Step-1 model's
inputs); nothing is lost either way.
"""
from __future__ import annotations

import logging
import time

import cohere
from cohere.errors import TooManyRequestsError

from . import config
from .schemas import EntryParse, IntakeParse

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
FIRST_RETRY_DELAY = 2.0  # seconds; doubles per attempt

SYSTEM_PROMPT = """You are a clinical intake parser. Extract structured fields \
from a hospital admission note when they are present:
- name: the patient's name, e.g. from a "Patient:" line; null if only stated in the narrative
- age: the patient's age in years (integer)
- sex: "male" or "female" — take it from an explicit sex line or infer from \
"man/woman/Mr./Ms." in the note; null only when nothing indicates it
- reason: the stated reason for admission, condensed to a short phrase
- presenting_illness: the history of presenting illness, condensed to 1-3 sentences
- medical_history: each past medical condition as its own short item (no doses)
- medications: each home medication with its dose, one item each
- allergies: stated allergies, or "None" only when the note explicitly says so
- social_history: smoking status with pack-years, alcohol use, living situation
- family_history: relevant family history, condensed
Keep extracted wording close to the note. remaining_text must contain ONLY \
content that fits no field — typically vital signs, physical examination, \
laboratory results, ECG, imaging, and their own section headings (e.g. \
"Initial Vital Signs:"). NEVER include in remaining_text the labels, \
headings, or table scaffolding of sections whose content you extracted into \
fields — no "Patient:", "Age:", "Reason for admission:", "History of \
Presenting Illness", "Past Medical History", "Home Medications", "Allergies:", \
"Social history:", "Family history:", or medication-table headers — and no \
leftover empty lines where those sections were. Use null or empty lists for \
fields that are absent; never guess. Return only the JSON object."""


def parse_note(text: str) -> IntakeParse:
    """Run one extraction call over the note text and return the typed result."""
    response = _chat(text)
    parsed = IntakeParse.model_validate_json(response)
    return parsed


ENTRY_SYSTEM_PROMPT = """You are a clinical note parser for emergency-department \
follow-up entries. Extract structured fields when present:
- reason: the reason for this visit, condensed to a short phrase
- presenting_illness: the history of the presenting illness, condensed to 1-3 sentences
- medical_history: each past medical condition as its own short item (no doses)
- medications: each medication with its dose, one item each
- allergies: stated allergies, or "None" only when explicitly stated
- social_history: smoking status with pack-years, alcohol use, living situation
- family_history: relevant family history, condensed
- vitals: initial vital signs — blood_pressure (e.g. "148/92 mmHg"), heart_rate \
(e.g. "98/min"), respiratory_rate, temperature, spo2; null when absent
- lab_results: each laboratory result as its own item with value and unit \
(e.g. "High-sensitivity troponin I 342 ng/L")
- ecg_findings: the ECG interpretation, condensed
Every field is always present in the output: use null for unknown scalars and \
empty lists for unknown lists; never guess. Keep extracted wording close to \
the note. Collect everything that fits no field — physical exam, imaging, \
nursing notes — verbatim in remaining_text, preserving the original order. \
Return only the JSON object."""


def parse_entry_note(text: str) -> EntryParse:
    """One extraction call over a follow-up entry note (visit/lab/diagnostic)."""
    response = _chat(text, system=ENTRY_SYSTEM_PROMPT, schema=EntryParse)
    return EntryParse.model_validate_json(response)


def _chat(
    text: str,
    *,
    system: str = SYSTEM_PROMPT,
    schema: type[IntakeParse] | type[EntryParse] = IntakeParse,
) -> str:
    client = cohere.ClientV2()  # CO_API_KEY comes from the env loaded by config
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": f'Admission note:\n"""\n{text}\n"""'},
    ]
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = client.chat(
                model=config.FAST_CHAT_MODEL,
                messages=messages,
                response_format={
                    "type": "json_object",
                    "json_schema": schema.model_json_schema(),
                },
                temperature=0.0,
            )
            return "".join(
                getattr(b, "text", "") for b in response.message.content if b.type == "text"
            )
        except TooManyRequestsError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Cohere rate-limited; retrying in %.0fs", delay)
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")
