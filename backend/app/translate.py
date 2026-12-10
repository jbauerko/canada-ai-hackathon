"""Cohere translation: one batched call turns UI strings into a target locale.

Translation is presentation-only: canonical case data stays English and
translated text is never stored back into the case, ML features, or the RAG
index (per the API contract). Quotes are verbatim provenance and are never
translated — only the frontend's display copy passes through here.
"""
from __future__ import annotations

import json
import logging
import time

import cohere
from cohere.errors import TooManyRequestsError

from . import config

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
FIRST_RETRY_DELAY = 2.0  # seconds; doubles per attempt

# Presentation-layer cache: repeated strings (labels, value summaries) in the
# same locale skip the API entirely. In-memory only, like the case store.
_CACHE: dict[tuple[str, str], str] = {}

SYSTEM_PROMPT = """You are a clinical translation engine.
Translate each input text into the target language.
Preserve clinical meaning exactly; keep numbers, units (mmol/L, mmHg, %), and
medication names unchanged.
Return a JSON object with a "translations" array holding one translation per
input text, in the same order as the input.
"""

# north-small-translate-1.0 rejects co.chat's response_format parameter
# ("response_format is not supported with the specified model" — verified
# live), unlike the fast chat model agent.py uses. The output shape is instead
# forced by the system prompt and strictly validated in _parse below.


def translate_texts(texts: list[str], target_language: str) -> list[str]:
    """Translate texts into target_language via one batched Cohere call.

    "en" is the identity short-circuit (before cache and API); cache hits make
    no API call, so only the misses are batched to the model.
    """
    if target_language == "en":
        return list(texts)
    missing = [t for t in texts if (t, target_language) not in _CACHE]
    if missing:
        translated = _chat(missing, target_language)
        for text, translation in zip(missing, translated):
            _CACHE[(text, target_language)] = translation
    return [_CACHE[(t, target_language)] for t in texts]


def _chat(texts: list[str], target_language: str) -> list[str]:
    client = cohere.ClientV2()  # CO_API_KEY comes from the env loaded by config
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"Target language: {target_language}\n"
            f"Texts: {json.dumps(texts, ensure_ascii=False)}",
        },
    ]
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = client.chat(
                model=config.TRANSLATE_MODEL,
                messages=messages,
                temperature=0.0,
            )
            return _parse(response, len(texts))
        except TooManyRequestsError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Cohere rate-limited; retrying in %.0fs", delay)
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


def _parse(response: cohere.V2ChatResponse, expected: int) -> list[str]:
    """The model may emit thinking blocks before the text block, so filter by
    block type instead of assuming an order. Raises ValueError on malformed or
    incomplete output."""
    text = "".join(
        getattr(b, "text", "") for b in response.message.content if b.type == "text"
    )
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"translation output is not valid JSON: {e}") from e
    # prompted shape: {"translations": [...]}; a bare array is also accepted
    translations = parsed.get("translations") if isinstance(parsed, dict) else parsed
    if (
        not isinstance(translations, list)
        or not all(isinstance(t, str) for t in translations)
        or len(translations) != expected
    ):
        raise ValueError(
            "translation output must be a 'translations' string array matching "
            "the input count"
        )
    return translations
