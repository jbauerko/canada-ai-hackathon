"""Image questions, adapted from Stage 2's look."""
from .chat import ask
from .client import image_data


def look(data, mime, question, *, system, model):
    # Photo transcription runs longer than plain chat on dense scans; the 45 s
    # chat default cuts off legitimate full lab reports, so vision gets its own
    # budget. (Full-page documents still exceed any chat budget — those are
    # the Parse model's job, via the triage-sheet flow.)
    return ask([
        {"type": "image_url", "image_url": {"url": image_data(data, mime), "detail": "high"}},
        {"type": "text", "text": question},
    ], system=system, model=model, operation="photo transcription", temperature=0.0, timeout=90)
