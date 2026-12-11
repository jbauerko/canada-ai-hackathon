"""Read a triage form and prepare an editable intake draft."""
from __future__ import annotations

from contextlib import closing
from io import BytesIO
from threading import Lock

from cohere_kit.parse import parse_page

from . import config, vision

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PAGES = 4
MAX_PAGE_SIDE = 2400
MAX_TEXT_CHARS = 20_000
_PDF_LOCK = Lock()


class InvalidSheet(ValueError):
    """The upload is invalid or could not be read in full."""


def _pdf_images(data: bytes) -> list[tuple[str, bytes]]:
    from pypdfium2 import PdfDocument, PdfiumError

    images = []
    # PDFium calls must not run concurrently in a process.
    with _PDF_LOCK:
        try:
            with PdfDocument(data) as document:
                if not 1 <= len(document) <= MAX_PAGES:
                    raise InvalidSheet(f"Upload a PDF with 1–{MAX_PAGES} pages")
                for index in range(len(document)):
                    with closing(document[index]) as page:
                        width, height = page.get_size()
                        if min(width, height) <= 0:
                            raise InvalidSheet("PDF page has invalid dimensions")
                        scale = min(2.5, MAX_PAGE_SIDE / max(width, height))
                        with closing(page.render(scale=scale)) as bitmap:
                            with BytesIO() as output:
                                bitmap.to_pil().save(output, format="JPEG", quality=90)
                                images.append(("image/jpeg", output.getvalue()))
        except PdfiumError as exc:
            raise InvalidSheet("Couldn't render this PDF. Try an unlocked PDF or a photo.") from exc
    return images


MAX_TEXT_LAYER_PAGES = 30
MIN_TEXT_LAYER_CHARS = 80


def text_layer(data: bytes) -> str | None:
    """The text a PDF itself carries, or None for a scan. Exact and instant, so it is tried before OCR: a record
    exported from a chart system never needs to be rendered to pixels and read back."""
    import re
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        pages = PdfReader(BytesIO(data)).pages
        if len(pages) > MAX_TEXT_LAYER_PAGES:
            return None
        text = "\n\n".join(page.extract_text() or "" for page in pages)
    except (PyPdfError, ValueError, KeyError):
        return None
    if len(re.sub(r"\s", "", text)) < MIN_TEXT_LAYER_CHARS:
        return None
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{2,}", "  ", text.replace("\r", ""))).strip()


def transcribe_sheet(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        text = text_layer(data)
        if text is not None:
            if len(text) > MAX_TEXT_CHARS:
                raise InvalidSheet("The extracted triage sheet exceeds 20,000 characters")
            return text
        images = _pdf_images(data)
    else:
        try:
            vision.resolve_image_name(data, None)
        except ValueError as exc:
            raise InvalidSheet("Upload a PDF, JPG, PNG or WebP triage sheet") from exc
        # Parse reads about the same pixel range as vision: photos taken at
        # full size (2 MB+ scans) time out or come back empty, so they are
        # brought down and re-encoded before the call — as PDF pages already
        # are at render time.
        image, mime = vision.downscale(data)
        if mime not in {"image/jpeg", "image/png", "image/webp"}:
            raise InvalidSheet("Upload a PDF, JPG, PNG or WebP triage sheet")
        images = [(mime, image)]

    pages = [parse_page(image, mime, model=config.PARSE_MODEL, timeout=config.PARSE_TIMEOUT_SECONDS)
             for mime, image in images]

    text = "\n\n".join(page for page in pages if page)
    if not text:
        raise InvalidSheet("No readable text was found in the triage sheet")
    if len(text) > MAX_TEXT_CHARS:
        raise InvalidSheet("The extracted triage sheet exceeds 20,000 characters")
    return text
