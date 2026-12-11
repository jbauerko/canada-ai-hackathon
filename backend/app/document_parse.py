"""Read one clinical document (a PDF with a text layer, a scan or a photo) into form-ready fields.

The demo record arrives as separate documents at separate times: triage sheet, ECG report, history and physical,
medication reconciliation, laboratory report, chest X-ray, repeat troponin. Each is classified, its labelled times are
read deterministically from the page header, and Cohere is asked for the two things it is good at: mapping the text
onto the follow-up form, and drafting model-ready lab and ECG evidence (every value quote-checked, see
evidence_draft). Nothing here is saved; the clinician reviews the form and the drafts first.

Times are the part not to leave to a model. A header row of labels over a row of values ("COLLECTION", "REPORTED") is
read by column, a time without a date takes the document's date, and a zone abbreviation (EST) is honoured; a time
with no zone is read in the hospital's zone. Lab collection and report times and ECG acquisition times come from there,
and a row's own clock time (the repeat troponin's "11:15 EST") wins over the header.

Text layer first: a PDF that carries real text is read exactly and instantly; only scans and photos go through Cohere
Parse (triage.transcribe_sheet).
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from io import BytesIO
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from . import evidence_draft, intake_parse, triage
from .schemas import EntryParse

logger = logging.getLogger(__name__)

DocumentType = Literal["triage", "ecg", "history_physical", "medications", "laboratory", "troponin", "imaging", "other"]
HOSPITAL_ZONE = ZoneInfo(os.getenv("DOCUMENT_TIMEZONE", "America/Toronto"))
ZONES = {"EST": -5, "EDT": -4, "CST": -6, "CDT": -5, "MST": -7, "MDT": -6, "PST": -8, "PDT": -7, "UTC": 0, "GMT": 0}
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
MIN_TEXT_CHARS = 80  # below this a PDF has no usable text layer (a scan)

DATE_TIME = re.compile(r"(\d{1,2})\s+([A-Za-z]{3})[A-Za-z]*\s+(\d{4})\s+(\d{1,2}):(\d{2})(?:\s*([A-Z]{2,4}))?")
TIME = re.compile(r"\b(\d{1,2}):(\d{2})(?:\s*([A-Z]{2,4}))?\b")
LABEL_ROW = re.compile(r"^[A-Z][A-Z0-9 /().&'-]*$")

# Header labels by what they time. Matched on the label text, most specific first.
COLLECTED = ("INITIAL COLLECTION", "COLLECTION", "COLLECTED", "SPECIMEN", "DRAWN")
RESULTED = ("REPORTED", "REPORT TIME", "RESULTED")
PERFORMED = ("ACQUISITION", "ECG TIME", "PERFORMED", "EXAM TIME")
ASSESSED = ("TRIAGE TIME", "TIME OF TRIAGE", "ASSESSMENT TIME", "ASSESSED")  # a triage form's own moment


class Stamp(BaseModel):
    label: str
    at: datetime  # UTC


class DocumentLab(evidence_draft.LabDraft):
    result_id: str
    resulted_at: datetime | None
    already_recorded: bool = False


class DocumentEcg(evidence_draft.EcgDraft):
    already_recorded: bool = False


class DocumentBatch(BaseModel):
    documents: list["DocumentDraft"]


class DocumentDraft(BaseModel):
    document_type: DocumentType
    title: str
    document_time: datetime | None  # when the document says it was written, UTC
    stamps: list[Stamp]
    source_text: str
    entry: EntryParse | None  # null when the form mapping failed: the text is still returned
    labs: list[DocumentLab]
    ecgs: list[DocumentEcg]
    rejected: list[evidence_draft.Rejected]
    warnings: list[str]


class InvalidDocument(ValueError):
    pass


# ---- reading the file ----

def _compact(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", "  ", text.replace("\r", ""))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


MAX_DOCUMENTS = 10


def read(data: bytes) -> list[tuple[str, str]]:
    """The documents in a file, each as (text for the models, layout text for the header times).

    A PDF with a text layer is split where a page opens with a document banner (a title block carrying its own
    date and time), so one combined record becomes its separate documents while a long report's continuation pages
    stay with it. A scan or photo is one document read through Cohere Parse and has no layout text."""
    if data.startswith(b"%PDF-"):
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        try:
            pages = PdfReader(BytesIO(data)).pages
            if not 1 <= len(pages) <= 3 * MAX_DOCUMENTS:
                raise InvalidDocument(f"Upload a PDF with 1–{3 * MAX_DOCUMENTS} pages")
            texts = [(page.extract_text() or "", page.extract_text(extraction_mode="layout") or "") for page in pages]
        except PyPdfError as exc:
            raise InvalidDocument("Couldn't read this PDF. Try an unlocked PDF or a photo.") from exc
        if all(len(re.sub(r"\s", "", plain)) >= MIN_TEXT_CHARS // 2 for plain, _ in texts) \
                and sum(len(re.sub(r"\s", "", plain)) for plain, _ in texts) >= MIN_TEXT_CHARS:
            documents: list[list[tuple[str, str]]] = []
            for plain, layout in texts:
                banner = DATE_TIME.search("\n".join(plain.splitlines()[:4]))
                if banner or not documents:
                    documents.append([])
                documents[-1].append((plain, layout))
            if len(documents) > MAX_DOCUMENTS:
                raise InvalidDocument(f"Upload at most {MAX_DOCUMENTS} documents at once")
            return [(_compact("\n\n".join(p for p, _ in group))[: triage.MAX_TEXT_CHARS],
                     "\n\n".join(l for _, l in group)) for group in documents]
    if data.startswith(b"%PDF-"):
        try:
            return [(triage.transcribe_sheet(data), "")]
        except triage.InvalidSheet as exc:
            raise InvalidDocument(str(exc)) from exc
    try:
        return [(triage.transcribe_sheet(data), "")]
    except triage.InvalidSheet as exc:
        raise InvalidDocument(str(exc)) from exc


# ---- classifying ----

_TYPES: list[tuple[DocumentType, re.Pattern]] = [
    ("troponin", re.compile(r"REPEAT\s+(HIGH[- ]SENSITIVITY\s+)?TROPONIN|SERIAL\s+TROPONIN|TROPONIN\s+REPORT")),
    ("ecg", re.compile(r"\bECG\b|ELECTROCARDIOGRAM|\bEKG\b|12[- ]LEAD")),
    ("history_physical", re.compile(r"HISTORY\s+AND\s+PHYSICAL|HISTORY\s*&\s*PHYSICAL|PHYSICIAN\s+ASSESSMENT|\bH\s*&\s*P\b")),
    ("medications", re.compile(r"MEDICATION\s+RECONCILIATION|HOME\s+MEDICATIONS?|MEDICATION\s+HISTORY")),
    ("imaging", re.compile(r"X[- ]?RAY|RADIOLOG|\bCT\b|ULTRASOUND|ECHOCARDIOGRAM|IMAGING|\bMRI\b")),
    ("laboratory", re.compile(r"LABORATOR|RESULTS\s+RECORD|\bLAB\b")),
    ("triage", re.compile(r"TRIAGE|VITAL\s+SIGNS|NURSING\s+RECORD")),
]


def _title_case(line: str) -> str:
    small = {"and", "of", "the", "for", "to", "in", "on"}
    words = line.lower().split()
    cased = [w if (i and w in small) else w.capitalize() for i, w in enumerate(words)]
    return " ".join(cased).replace("Ecg", "ECG").replace("Hs", "hs").replace("X-Ray", "X-ray")


def title_of(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines[:4]:  # the department banner is line 1; the document's own title follows it
        if re.search(r"REPORT|TRIAGE|RESULTS|EXAMINATION|RECONCILIATION|ASSESSMENT|RECORD", line.upper()) \
                and "/" not in line and not DATE_TIME.search(line):
            return _title_case(line)
    return lines[0].title() if lines else "Document"


def classify(text: str) -> DocumentType:
    head = " ".join(text.upper().split("\n")[:6])
    for kind, pattern in _TYPES:
        if pattern.search(title_of(text).upper()) or pattern.search(head):
            return kind
    return "other"


# ---- times ----

def _at(day: tuple[int, int, int], hour: int, minute: int, zone: str | None) -> datetime | None:
    try:
        wall = datetime(day[0], day[1], day[2], hour, minute)
    except ValueError:
        return None
    if zone in ZONES:
        return wall.replace(tzinfo=timezone(timedelta(hours=ZONES[zone]))).astimezone(timezone.utc)
    if zone:  # a zone we do not know is a time we cannot place
        return None
    return wall.replace(tzinfo=HOSPITAL_ZONE).astimezone(timezone.utc)


def _full(match: re.Match) -> tuple[tuple[int, int, int], int, int, str | None] | None:
    month = MONTHS.get(match[2].lower())
    if month is None:
        return None
    return (int(match[3]), month, int(match[1])), int(match[4]), int(match[5]), match[6]


def _segments(line: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group().strip()) for m in re.finditer(r"\S+(?: \S+)*", line)]


def stamps(layout: str) -> tuple[datetime | None, list[Stamp], tuple[int, int, int] | None, str | None]:
    """(document time, labelled times, the document's date, its zone) from the page header."""
    lines = layout.splitlines()
    first = DATE_TIME.search(layout)
    parsed = _full(first) if first else None
    day, zone = (parsed[0], parsed[3]) if parsed else (None, None)
    document_time = _at(*parsed) if parsed else None
    found: list[Stamp] = []
    index = 0
    while index < len(lines) - 1:
        labels = _segments(lines[index])
        if not labels or not all(LABEL_ROW.match(text) for _, text in labels):
            index += 1
            continue
        following = next((j for j in range(index + 1, min(index + 3, len(lines))) if lines[j].strip()), None)
        if following is None:
            break
        next_segments = _segments(lines[following])
        if next_segments and all(LABEL_ROW.match(text) for _, text in next_segments):
            index += 1  # a title above the real label row, not a label row with values under it
            continue
        for start, text in _segments(lines[following]):
            owner = max((l for l in labels if l[0] <= start + 2), key=lambda l: l[0], default=None)
            full, bare = DATE_TIME.fullmatch(text), TIME.fullmatch(text)
            when = None
            if full and _full(full):
                date_part, hour, minute, tz = _full(full)
                day = day or date_part
                zone = zone or tz
                when = _at(date_part, hour, minute, tz or zone)
            elif bare and day:
                when = _at(day, int(bare[1]), int(bare[2]), bare[3] or zone)
            if owner and when:
                found.append(Stamp(label=owner[1], at=when))
        index = following + 1
    return document_time, found, day, zone


def _stamp_for(found: list[Stamp], names: tuple[str, ...]) -> datetime | None:
    for name in names:  # most specific label first
        for stamp in found:
            if stamp.label == name:
                return stamp.at
    return None


def _row_time(quote: str, text: str, day, zone) -> datetime | None:
    """The clock time on the table row that holds the quote (the model often quotes just "342 ng/L")."""
    at = text.find(quote)
    if at < 0 or day is None:
        return None
    start = text.rfind("\n", 0, at) + 1
    end = text.find("\n", at + len(quote))
    match = TIME.search(text[start: end if end >= 0 else len(text)])
    if not match:
        return None
    return _at(day, int(match[1]), int(match[2]), match[3] or zone)


def _utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- the whole document ----

def parse(store, case_id: str, data: bytes) -> DocumentBatch:
    """Every document in the file, in the order they were written. A result that an earlier document in the same
    upload already carries (a repeat report lists the first troponin again) is marked as already recorded."""
    sources = read(data)
    with ThreadPoolExecutor(max_workers=min(4, len(sources))) as pool:
        drafts = list(pool.map(lambda source: parse_one(store, case_id, *source), sources))
    drafts.sort(key=lambda draft: draft.document_time or datetime.max.replace(tzinfo=timezone.utc))
    seen: set[tuple[str, str]] = set()
    for draft in drafts:
        for lab in draft.labs:
            key = (lab.test_name, _utc(lab.collected_at))
            lab.already_recorded = lab.already_recorded or key in seen
            seen.add(key)
    return DocumentBatch(documents=drafts)


def parse_one(store, case_id: str, text: str, layout: str) -> DocumentDraft:
    kind, title = classify(text), title_of(text)
    document_time, found, day, zone = stamps(layout)
    warnings: list[str] = []

    with store._conn() as conn:
        presentation = conn.execute("SELECT presentation_time FROM patients WHERE id=?", (case_id,)).fetchone()
        known_labs = {(r[0], r[1]) for r in conn.execute(
            "SELECT test_name, collection_time FROM labs WHERE patient_id=?", (case_id,))}
        known_ecgs = {r[0] for r in conn.execute("SELECT performed_date_time FROM ecg WHERE patient_id=?", (case_id,))}

    wants_evidence = kind in {"laboratory", "troponin", "ecg", "other"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        entry_job = pool.submit(intake_parse.parse_entry_note, text, document=True)
        evidence_job = pool.submit(evidence_draft.draft, text, presentation[0] if presentation else None) \
            if wants_evidence else None
        try:
            entry = entry_job.result()
        except Exception as exc:  # the form mapping is a convenience; the text itself is still returned
            logger.warning("Document form mapping failed: %s", type(exc).__name__)
            entry, warnings = None, warnings + ["The form could not be filled automatically; the text is in the notes box."]
        draft = evidence_draft.EvidenceDraft(labs=[], ecgs=[], rejected=[], model="")
        if evidence_job is not None:
            try:
                draft = evidence_job.result()
            except Exception as exc:
                logger.warning("Document evidence drafting failed: %s", type(exc).__name__)
                warnings.append("Lab and ECG results could not be drafted from this document.")

    if kind == "triage":  # the triage time is the assessment time: the card's time, ahead of the header's
        document_time = _stamp_for(found, ASSESSED) or document_time
    collected, resulted = _stamp_for(found, COLLECTED), _stamp_for(found, RESULTED)
    performed = _stamp_for(found, PERFORMED)
    labs: list[DocumentLab] = []
    for lab in draft.labs:
        when = _row_time(lab.quote, text, day, zone) or collected or lab.collected_at
        if when is None:
            draft.rejected.append(evidence_draft.Rejected(quote=lab.quote, reason="the document gives no collection time"))
            continue
        reported = resulted if resulted and resulted >= when else (document_time if document_time and document_time >= when else None)
        digest = hashlib.sha1(f"{lab.test_name}|{_utc(when)}".encode()).hexdigest()[:16]
        labs.append(DocumentLab(**{**lab.model_dump(), "collected_at": when}, result_id=f"doc-{digest}",
                                resulted_at=reported, already_recorded=(lab.test_name, _utc(when)) in known_labs))
    ecgs = []
    for ecg in draft.ecgs:
        when = performed or document_time or ecg.performed_at
        ecgs.append(DocumentEcg(**{**ecg.model_dump(), "performed_at": when},
                                already_recorded=bool(when) and _utc(when) in known_ecgs))

    return DocumentDraft(document_type=kind, title=title, document_time=document_time, stamps=found,
                         source_text=text, entry=entry, labs=labs, ecgs=ecgs, rejected=draft.rejected,
                         warnings=warnings)
