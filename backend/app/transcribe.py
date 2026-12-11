"""Cohere transcription: one speech-to-text call per submitted audio.

Sends the raw recording to the transcribe model with the note's language,
returning the transcript the clinician reviews before committing it as an
entry (human-in-the-loop, per the API contract).
"""
from __future__ import annotations

from cohere_kit.transcribe import transcribe_audio

from . import config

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


# Speech models invent text for silence (a silent WAV came back live as " Thank you."), and a dictated note that
# says something the clinician never said is worse than no note. A 16-bit WAV (what the frontend uploads) whose
# loudest sample stays under about -40 dBFS has no speech in it, so it is refused before any call is made.
SILENCE_PEAK = 330  # of 32767


def is_silent(audio: bytes) -> bool:
    """True for a readable 16-bit PCM WAV with no sample above SILENCE_PEAK. Other formats are never judged."""
    import io
    import sys
    import wave
    from array import array
    try:
        with wave.open(io.BytesIO(audio)) as recording:
            if recording.getsampwidth() != 2:
                return False
            frames = recording.readframes(recording.getnframes())
    except (wave.Error, EOFError):
        return False
    samples = array("h")
    samples.frombytes(frames[: len(frames) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return len(samples) > 0 and max(map(abs, samples)) < SILENCE_PEAK


def transcribe(audio: bytes, filename: str, language: str) -> str:
    return transcribe_audio(audio, filename, language=language, model=config.TRANSCRIBE_MODEL)
