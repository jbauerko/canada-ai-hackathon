"""Cohere vision: one image-to-text call per submitted photo.

A clinician photographs an ECG printout or a paper lab report; the vision
model transcribes the clinically relevant text visible in the image. The
transcription fills the Add-entry form's content field for the clinician to
review before committing it as an entry (human-in-the-loop, per the API
contract), so provenance quotes from the downstream extraction stay
machine-checkable against reviewable text.
"""
from __future__ import annotations

import base64
import logging
import time

import cohere
from cohere.errors import TooManyRequestsError

from . import config

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
FIRST_RETRY_DELAY = 2.0  # seconds; doubles per attempt

# Image formats Cohere's chat vision accepts. The frontend downsizes camera
# photos to JPEG before upload; this sniffing is the server-side safety net
# for extensionless uploads.
SUPPORTED_EXTENSIONS = ("png", "jpg", "jpeg", "webp", "gif")

SYSTEM_PROMPT = """You transcribe the clinically relevant text visible in a clinical photo.
The photo is typically an ECG printout, a lab report, or a referral letter.
Respond with a faithful transcription of that text, nothing else.
Rules:
- Reproduce values and printed text verbatim, including printed ECG
  measurements and interpretation.
- Do NOT interpret, diagnose, or invent: transcribe only text that is
  actually visible in the photo.
- If no clinically relevant text is visible in the photo, respond with
  exactly: NO READABLE TEXT
- Output plain text only, no commentary or markdown."""


def resolve_image_name(image: bytes, filename: str | None) -> str:
    """Return the filename to map a MIME type from: trust a supported
    extension, otherwise sniff the format from magic bytes so extensionless
    uploads still work. Raises ValueError when the format isn't supported."""
    name = (filename or "").lower()
    for ext in SUPPORTED_EXTENSIONS:
        if name.endswith("." + ext):
            return filename or f"image.{ext}"
    if image[:4] == b"\x89PNG":
        return "image.png"
    if image[:3] == b"\xff\xd8\xff":
        return "image.jpg"
    if image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        return "image.webp"
    if image[:6] in (b"GIF87a", b"GIF89a"):
        return "image.gif"
    raise ValueError(
        "unsupported image format — supported types: png, jpg, jpeg, webp, gif"
    )


def image_mime(filename: str) -> str:
    """Map the resolved image filename's extension to a MIME type."""
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "png":
        return "image/png"
    if ext in ("jpg", "jpeg"):
        return "image/jpeg"
    if ext == "webp":
        return "image/webp"
    if ext == "gif":
        return "image/gif"
    raise ValueError(f"unsupported image extension: {filename}")


def read_image(image: bytes, filename: str) -> str:
    """Run one vision chat call over the image and return the transcription."""
    data_url = (
        f"data:{image_mime(filename)};base64,"
        f"{base64.b64encode(image).decode('ascii')}"
    )
    client = cohere.ClientV2()  # CO_API_KEY comes from the env loaded by config
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": "Transcribe the clinically relevant text visible in this photo.",
                },
                {
                    "type": "image_url",
                    "image_url": {"url": data_url, "detail": "high"},
                },
            ],
        },
    ]
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = client.chat(
                model=config.VISION_MODEL,
                messages=messages,
                temperature=0.0,
            )
            text, thinking = _text_and_thinking(response)
            logger.debug("vision thinking trace: %s", thinking)
            return text
        except TooManyRequestsError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Cohere rate-limited; retrying in %.0fs", delay)
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


def _text_and_thinking(response: cohere.V2ChatResponse) -> tuple[str, str]:
    """The vision model may emit thinking blocks before the text block,
    so filter by block type instead of assuming an order (mirrors agent.py)."""
    blocks = response.message.content
    text = "".join(getattr(b, "text", "") for b in blocks if b.type == "text")
    thinking = "".join(
        getattr(b, "thinking", "") for b in blocks if b.type == "thinking"
    )
    return text, thinking
