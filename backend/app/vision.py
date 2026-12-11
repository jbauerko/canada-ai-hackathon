"""Cohere vision: one image-to-text call per submitted photo.

A clinician photographs an ECG printout or a paper lab report; the vision
model transcribes the clinically relevant text visible in the image. The
transcription fills the Add-entry form's content field for the clinician to
review before committing it as an entry (human-in-the-loop, per the API
contract), so provenance quotes from the downstream extraction stay
machine-checkable against reviewable text.
"""
from __future__ import annotations

import io

from cohere_kit.vision import look

from . import config

# Image formats Cohere's chat vision accepts. The frontend downsizes camera
# photos to JPEG before upload; this sniffing is the server-side safety net
# for extensionless uploads.
SUPPORTED_EXTENSIONS = ("png", "jpg", "jpeg", "webp", "gif")

# Cohere's high-detail vision reads about this many pixels on the long edge;
# beyond it the call slows to a timeout without gaining legibility on scans.
# The frontend downsizes camera photos, but direct uploads (original scans,
# screenshots) arrive at full size — so the server brings them down too.
MAX_EDGE = 1568
JPEG_QUALITY = 85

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


def downscale(image: bytes) -> tuple[bytes, str]:
    """Bring a photo inside Cohere's high-detail reading range: cap the long
    edge at MAX_EDGE and re-encode as JPEG (scans and photographs carry no
    meaningful loss). Small JPEGs pass through untouched; animated GIFs (the
    endpoint refuses them anyway) pass through as-is. Returns the bytes and
    their MIME type."""
    from PIL import Image

    opened = Image.open(io.BytesIO(image))
    if getattr(opened, "is_animated", False):
        return image, image_mime(resolve_image_name(image, None))
    width, height = opened.size
    if max(width, height) > MAX_EDGE:
        scale = MAX_EDGE / max(width, height)
        opened = opened.resize((round(width * scale), round(height * scale)), Image.LANCZOS)
    if opened.mode != "RGB":
        opened = opened.convert("RGB")
    buffer = io.BytesIO()
    opened.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    return buffer.getvalue(), "image/jpeg"


def read_image(image: bytes, filename: str) -> str:
    data, mime = downscale(image)
    return look(data, mime, "Transcribe the clinically relevant text visible in this photo.",
                system=SYSTEM_PROMPT, model=config.VISION_MODEL)
