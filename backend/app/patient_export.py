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
BOLD = re.compile(r"\*\*(.+?)\*\*", re.DOTALL)  # the frontend keeps <strong> as ** through its DOM extraction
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


class TextReceipt(BaseModel):
    queued: int
    total: int


def _font_tag(match: re.Match[str]) -> str:
    value = match.group()
    font = "NotoSansGurmukhi" if re.search(r"[\u0a00-\u0a7f]", value) else "NotoSansDevanagari"
    return f'<font name="{font}">{value}</font>'


def report_markup(text: str) -> str:
    """One report line as ReportLab markup: the DOM extraction's **bold** markers become
    <b> runs, everything the text carried is escaped, and Indic runs get a font with the glyphs."""
    markup = BOLD.sub(r"<b>\1</b>", escape(text))
    return INDIC_TEXT.sub(_font_tag, markup).replace("\n", "<br/>")


def pdf(report: ClinicalReport) -> bytes:
    output = BytesIO()
    document = SimpleDocTemplate(output, title=report.title)
    styles = getSampleStyleSheet()
    styles["Heading2"].textColor = colors.HexColor("#203B52")
    for style in ("BodyText", "Heading1", "Heading2", "Heading3"):
        styles[style].shaping = 1

    def paragraph(text: str, style: str = "BodyText") -> Paragraph:
        return Paragraph(report_markup(text), styles[style])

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


# --- The PDF by text message (MMS) -------------------------------------------
# Twilio accepts application/pdf as MMS media (up to 5 MB per message), so the
# full report goes out as its own PDF in one message rather than as many SMS
# parts. Twilio fetches MMS media from a public URL, so the file is served from
# this server and EXPORTS_BASE_URL must name an address Twilio can reach (a
# deployment or a tunnel; localhost will not do). Some carriers and handsets
# show a PDF as a download link rather than inline.

MMS_MAX_BYTES = 5 * 1024 * 1024
PDF_FILENAME = "ClinicalReport.pdf"  # Twilio: 20 ASCII characters or fewer
_PDF_TTL_SECONDS = 15 * 60
_PDF_CACHE: dict[str, tuple[float, bytes]] = {}  # token -> (expires, pdf)


class PdfExport(BaseModel):
    """The full report as one MMS carrying the report's PDF."""
    phone: str = Field(pattern=r"^\+[1-9][0-9]{7,14}$")
    report: ClinicalReport


def serve_pdf(token: str) -> bytes | None:
    """The cached PDF for Twilio's fetch, or None when the token expired or never existed."""
    entry = _PDF_CACHE.get(token)
    if entry is None or entry[0] < time.monotonic():
        return None
    return entry[1]


def pdf_export(body: PdfExport) -> TextReceipt:
    if not all((config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN, config.TWILIO_PHONE_NUMBER)):
        raise HTTPException(503, "Text exports are unavailable until Twilio is configured.")
    base = (config.EXPORTS_BASE_URL or "").strip().rstrip("/")
    if not base:
        raise HTTPException(
            503,
            "Texting the PDF needs EXPORTS_BASE_URL — this server's public URL — "
            "so Twilio can fetch the file. Set it to the address Twilio can reach.",
        )
    document = pdf(body.report)
    if len(document) > MMS_MAX_BYTES:
        raise HTTPException(422, "This report's PDF is over the 5 MB MMS limit. Download or print it instead.")

    from requests import RequestException
    from twilio.base.exceptions import TwilioException
    from twilio.http.http_client import TwilioHttpClient
    from twilio.rest import Client

    now = time.monotonic()
    for stale in [token for token, (expires, _) in _PDF_CACHE.items() if expires < now]:
        del _PDF_CACHE[stale]
    token = uuid.uuid4().hex
    _PDF_CACHE[token] = (now + _PDF_TTL_SECONDS, document)

    client = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN, http_client=TwilioHttpClient(timeout=10))
    try:
        message = client.messages.create(
            to=body.phone,
            from_=config.TWILIO_PHONE_NUMBER,
            body=body.report.title,
            media_url=[f"{base}/exports/files/{token}/{PDF_FILENAME}"],
        )
    except (TwilioException, RequestException):
        return TextReceipt(queued=0, total=1)
    return TextReceipt(queued=0 if message.status in {"failed", "undelivered", "canceled"} else 1, total=1)
