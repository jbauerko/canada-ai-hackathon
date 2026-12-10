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

# Containers Cohere's transcribe API accepts (its 400 error lists them). The
# frontend converts browser recordings (webm/mp4) to WAV before upload; this
# sniffing is the server-side safety net for extensionless uploads.
SUPPORTED_EXTENSIONS = ("flac", "mp3", "mpeg", "mpga", "ogg", "wav")


def resolve_audio_name(audio: bytes, filename: str | None) -> str:
    """Return the filename to hand Cohere: trust a supported extension,
    otherwise sniff the container from magic bytes so extensionless uploads
    still work. Raises ValueError when the format can't be transcribed."""
    name = (filename or "").lower()
    for ext in SUPPORTED_EXTENSIONS:
        if name.endswith("." + ext):
            return filename or f"audio.{ext}"
    if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
        return "audio.wav"
    if audio[:4] == b"fLaC":
        return "audio.flac"
    if audio[:4] == b"OggS":
        return "audio.ogg"
    if audio[:3] == b"ID3" or (
        len(audio) > 1 and audio[0] == 0xFF and (audio[1] & 0xE0) == 0xE0
    ):
        return "audio.mp3"
    raise ValueError(
        "unsupported audio format — supported types: flac, mp3, mpeg, mpga, ogg, wav"
    )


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
