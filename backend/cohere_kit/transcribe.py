"""Audio transcription, adapted from Stage 2's transcribe_audio."""
from .client import REQUEST_OPTIONS, call, get_client


def transcribe_audio(data, filename, *, language, model):
    response = call("audio transcription", lambda: get_client().audio.transcriptions.create(
        model=model, language=language, file=(filename, data), temperature=0.0, request_options=REQUEST_OPTIONS,
    ))
    return response.text
