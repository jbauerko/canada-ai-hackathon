"""Render the clinician handoff and queue explicit SMS exports."""

from io import BytesIO
from pathlib import Path
import re
import time
import uuid
from threading import Lock
from typing import Annotated
from xml.sax.saxutils import escape

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from . import config

ReportText = Annotated[str, StringConstraints(max_length=20_000)]
FONTS = Path(__file__).with_name("fonts")
PDF_LOCK = Lock()  # ReportLab shares registered TrueType font instances between documents.
INDIC_TEXT = re.compile(r"[\u0900-\u097f\u200c\u200d]+|[\u0a00-\u0a7f\u200c\u200d]+")
for font in ("NotoSansDevanagari", "NotoSansGurmukhi"):
    pdfmetrics.registerFont(TTFont(font, str(FONTS / f"{font}.ttf")))


class ReportSection(BaseModel):
    heading: str = Field(max_length=200)
    lines: list[ReportText] = Field(max_length=500)


class ClinicalReport(BaseModel):
    title: str = Field(max_length=200)
    subject: str = Field(max_length=500)
    intro: list[ReportText] = Field(max_length=8)
    sections: list[ReportSection] = Field(max_length=20)


class TextExport(BaseModel):
    phone: str = Field(pattern=r"^\+[1-9][0-9]{7,14}$")
    text: str = Field(min_length=1, max_length=65_000)


class PageExport(BaseModel):
    """The full report as picture messages: its own PDF, rendered page by page."""
    phone: str = Field(pattern=r"^\+[1-9][0-9]{7,14}$")
    report: ClinicalReport


class TextReceipt(BaseModel):
    queued: int
    total: int


def pdf(report: ClinicalReport) -> bytes:
    output = BytesIO()
    document = SimpleDocTemplate(output, title=report.title)
    styles = getSampleStyleSheet()
    styles["Heading2"].textColor = colors.HexColor("#203B52")
    for style in ("BodyText", "Heading1", "Heading2", "Heading3"):
        styles[style].shaping = 1

    def font_tag(match: re.Match[str]) -> str:
        value = match.group()
        font = "NotoSansGurmukhi" if re.search(r"[\u0a00-\u0a7f]", value) else "NotoSansDevanagari"
        return f'<font name="{font}">{value}</font>'

    def paragraph(text: str, style: str = "BodyText") -> Paragraph:
        markup = INDIC_TEXT.sub(font_tag, escape(text)).replace("\n", "<br/>")
        return Paragraph(markup, styles[style])

    story = [paragraph(report.title, "Heading3"), paragraph(report.subject, "Heading1")]
    story.extend(paragraph(line) for line in report.intro if line)
    for section in report.sections:
        story.extend([Spacer(1, 8), paragraph(section.heading, "Heading2")])
        story.extend(paragraph(line) for line in section.lines if line)

    def page_number(canvas, doc):
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor("#475569"))
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 36, str(doc.page))

    with PDF_LOCK:
        document.build(story, onFirstPage=page_number, onLaterPages=page_number)
    return output.getvalue()


def _sms_parts(text: str) -> list[str]:
    # Leave room for the part number and for characters encoded with two units.
    remaining = text.strip()
    parts: list[str] = []
    while len(remaining.encode("utf-16-le")) > 1300:
        end = len(remaining.encode("utf-16-le")[:1300].decode("utf-16-le", errors="ignore"))
        boundary = max(remaining.rfind("\n", 0, end), remaining.rfind(" ", 0, end))
        end = boundary if boundary >= end // 2 else end
        parts.append(remaining[:end].rstrip())
        remaining = remaining[end:].lstrip()
    if remaining:
        parts.append(remaining)
    if len(parts) <= 1:
        return parts
    return [f"[{i}/{len(parts)}] {part}" for i, part in enumerate(parts, start=1)]


def text_export(body: TextExport) -> TextReceipt:
    if not all((config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN, config.TWILIO_PHONE_NUMBER)):
        raise HTTPException(503, "Text exports are unavailable until Twilio is configured.")
    parts = _sms_parts(body.text)
    if not parts:
        raise HTTPException(422, "The export has no text.")
    if len(parts) > 20:
        raise HTTPException(422, "This report is too long for SMS. Download or print it instead.")

    from requests import RequestException
    from twilio.base.exceptions import TwilioException
    from twilio.http.http_client import TwilioHttpClient
    from twilio.rest import Client

    client = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN, http_client=TwilioHttpClient(timeout=10))
    queued = 0
    for part in parts:
        try:
            message = client.messages.create(to=body.phone, from_=config.TWILIO_PHONE_NUMBER, body=part)
        except (TwilioException, RequestException):
            break
        if message.status in {"failed", "undelivered", "canceled"}:
            break
        queued += 1
    return TextReceipt(queued=queued, total=len(parts))


# --- Picture-message pages (MMS) ----------------------------------------------
# SMS carries text only, and MMS carries images only — never a PDF — so the
# closest the phone channel gets to "send the PDF" is the report's own PDF
# rendered one page per picture message. Twilio fetches MMS media from a public
# URL, so the pages are served from this server and EXPORTS_BASE_URL must name
# an address Twilio can reach (a deployment or a tunnel; localhost will not do).

MAX_MMS_PAGES = 20
_PAGE_TTL_SECONDS = 15 * 60
_PAGE_CACHE: dict[str, tuple[float, list[bytes]]] = {}  # token -> (expires, pages)


def page_images(report: ClinicalReport) -> list[bytes]:
    """The report as one PNG per PDF page, for MMS. PDFium renders one document at
    a time; the triage sheet renderer's lock guards the same library."""
    from contextlib import closing

    from pypdfium2 import PdfDocument

    from .triage import _PDF_LOCK

    pages: list[bytes] = []
    with _PDF_LOCK:
        with PdfDocument(pdf(report)) as document:
            for index in range(len(document)):
                with closing(document[index]) as page:
                    with closing(page.render(scale=2)) as bitmap:
                        buffer = BytesIO()
                        bitmap.to_pil().save(buffer, format="PNG")
                        pages.append(buffer.getvalue())
    return pages


def serve_page(token: str, index: int) -> bytes | None:
    """The cached page for Twilio's fetch, or None when the token expired or the page never existed."""
    entry = _PAGE_CACHE.get(token)
    if entry is None or entry[0] < time.monotonic() or not 0 <= index < len(entry[1]):
        return None
    return entry[1][index]


def page_export(body: PageExport) -> TextReceipt:
    if not all((config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN, config.TWILIO_PHONE_NUMBER)):
        raise HTTPException(503, "Text exports are unavailable until Twilio is configured.")
    base = (config.EXPORTS_BASE_URL or "").strip().rstrip("/")
    if not base:
        raise HTTPException(
            503,
            "Picture messages need EXPORTS_BASE_URL — this server's public URL — "
            "so Twilio can fetch the pages. Set it to the address Twilio can reach.",
        )
    pages = page_images(body.report)
    if not pages:
        raise HTTPException(422, "The export has no pages.")
    if len(pages) > MAX_MMS_PAGES:
        raise HTTPException(422, "This report has too many pages for picture messages. Download or print it instead.")

    from requests import RequestException
    from twilio.base.exceptions import TwilioException
    from twilio.http.http_client import TwilioHttpClient
    from twilio.rest import Client

    now = time.monotonic()
    for stale in [token for token, (expires, _) in _PAGE_CACHE.items() if expires < now]:
        del _PAGE_CACHE[stale]
    token = uuid.uuid4().hex
    _PAGE_CACHE[token] = (now + _PAGE_TTL_SECONDS, pages)
    media = [f"{base}/exports/pages/{token}/{index}.png" for index in range(len(pages))]

    client = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN, http_client=TwilioHttpClient(timeout=10))
    queued = 0
    for index, url in enumerate(media):
        try:
            message = client.messages.create(
                to=body.phone,
                from_=config.TWILIO_PHONE_NUMBER,
                body=f"Report page {index + 1} of {len(pages)}",
                media_url=[url],
            )
        except (TwilioException, RequestException):
            break
        if message.status in {"failed", "undelivered", "canceled"}:
            break
        queued += 1
    return TextReceipt(queued=queued, total=len(pages))
