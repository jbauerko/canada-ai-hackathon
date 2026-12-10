"""Cohere transcription: one speech-to-text call per submitted audio.

Sends the raw recording to the transcribe model with the note's language,
returning the transcript the clinician reviews before committing it as an
entry (human-in-the-loop, per the API contract).
"""
from __future__ import annotations

import logging
import time

import cohere
from cohere.errors import TooManyRequestsError

from . import config

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
FIRST_RETRY_DELAY = 2.0  # seconds; doubles per attempt


def transcribe(audio: bytes, filename: str, language: str) -> str:
    """Run one transcription call over the audio and return the transcript."""
    client = cohere.ClientV2()  # CO_API_KEY comes from the env loaded by config
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = client.audio.transcriptions.create(
                model=config.TRANSCRIBE_MODEL,
                language=language,
                file=(filename, audio),
                temperature=0.0,
            )
            return response.text
        except TooManyRequestsError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Cohere rate-limited; retrying in %.0fs", delay)
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")
