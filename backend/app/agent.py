"""Cohere agent: structured extraction calls per submitted note.

Forces JSON-schema output from the fast chat model, so the note's risk
factors arrive as typed Extraction data with verbatim provenance quotes.
A second call (extract_observations) pulls vitals, labs, ECG findings and
symptoms; its output is validated deterministically against the note and
the observation catalogue before anything reaches the model.
"""
from __future__ import annotations

import difflib
import logging
import re
import time

import cohere
from cohere.errors import TooManyRequestsError
from pydantic import BaseModel, ValidationError

from . import config
from . import observations as obs_catalogue
from .schemas import (
    CodedItem,
    ComplaintText,
    EcgReading,
    Encounter,
    EncounterExtraction,
    Extraction,
    Observation,
    ObservationExtraction,
    utcnow,
)

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
FIRST_RETRY_DELAY = 2.0  # seconds; doubles per attempt

SYSTEM_PROMPT = """You extract structured clinical facts from a single clinician note.
Respond with a JSON object matching the given schema, nothing else.
Rules:
- Report every tracked risk-factor key from the schema, in that order.
- Set present=true ONLY when the note explicitly supports the factor, and set
  quote to a verbatim substring copied exactly from the note. Set value to a
  short normalized summary (e.g. "type 2 diabetes, HbA1c 8.9%").
- If the note explicitly denies a factor, or reports a normal result that rules
  it out (e.g. a normal creatinine rules out chronic kidney disease), set
  present=false and quote the denial or the normal result.
- If the note does not mention a factor, set present=false with null value/quote.
- age_over_65: present=true only when the note states an age over 65; quote the age text.
- Fill name, age (in years), and sex ("male"/"female") only when the note states them; otherwise null.
- The note may be written in any language; extract from it regardless.
- quote is copied verbatim from the note, in the note's original language.
- value summaries are always written in English.
- Set language to the note's ISO-639-1 code ("en" for an English note; null
  only when the language is undetectable)."""


OBSERVATION_PROMPT = f"""You extract measured clinical observations from a single clinician note.
Respond with a JSON object matching the given schema, nothing else.

Tracked observation keys:
{obs_catalogue.prompt_catalogue()}

Rules:
- One record per measured value. Serial measurements of the same test (e.g. an
  initial and a repeat troponin) are separate records.
- Number keys: set value to the number exactly as written in the note and unit
  to the unit exactly as written. Never convert units, round, or compute values.
- A blood pressure like 148/92 gives two records (systolic_bp 148 and
  diastolic_bp 92) sharing the same quote.
- Finding/symptom keys: present=true when the note reports it, present=false
  when the note explicitly denies or rules it out (e.g. "No ST-segment
  elevation", "denies chest pain"). Omit keys the note does not mention.
- quote: a verbatim substring copied exactly from the note that contains the
  value or finding.
- time_hours: hours after presentation when the note states timing (initial or
  admission values = 0, "repeat at 3 hours" = 3); otherwise null.
- Skip historical baselines, reference ranges, and ranges of values (e.g.
  "baseline creatinine 160-180"): only current single measurements count.
- The note may be in any language; quotes stay in the note's language."""


ENCOUNTER_PROMPT = """You map a clinician note onto the input tables of an emergency-department
heart-attack prediction model. Respond with a JSON object matching the schema, nothing else.

- complaint_text: the patient's presenting complaint / history of presenting illness, copied
  VERBATIM from the note (one contiguous excerpt, at most ~4 sentences). null if absent.
- comorbidities: go through EVERY past-medical-history item one by one and report each one
  that matches an allowed category, with a verbatim quote. Map synonyms (e.g. "type 2 diabetes mellitus" ->
  "Diabetes", "peripheral arterial disease" -> "Peripheral vascular disease", "CKD stage
  G3b" -> "Chronic kidney disease", "CHF" -> "Congestive heart failure", "prior stroke/TIA"
  -> "Cerebrovascular disease"). Skip conditions with no matching category (e.g.
  hypertension, dyslipidemia) and conditions the note denies.
- admission_reasons: the reasons for presentation that match the allowed list (a note may
  give several, e.g. shortness of breath, sweating, nausea, lightheadedness), each with a
  verbatim quote. Only symptoms the patient HAS, never denied ones.
- ecgs: one record per ECG tracing. Fill only the attributes the note states; use "Normal"
  only when the note says that attribute is normal or explicitly absent (e.g. "No
  ST-segment elevation" with nothing else about ST -> st_segment "Normal"). "Normal sinus
  rhythm" -> rhythm "Normal sinus". "T-wave inversion(s)" / "inverted T waves" -> t_wave
  "Inverted". "Pathological Q waves" -> q_wave "Pathological".
  affected_region / conduction_abnormality: null unless stated ("None" only if stated).
  time_hours: hours after presentation if stated, else null. quote: verbatim ECG text.
- imaging: imaging studies ordered or done (a chest X-ray is "X-ray"), verbatim quote,
  time_hours if stated.
- Quotes are exact substrings of the note. Never invent findings."""


def extract(note: str) -> Extraction:
    """Run one extraction call over the note and return the typed result."""
    response = _chat(note, SYSTEM_PROMPT, Extraction)
    text, thinking = _text_and_thinking(response)
    logger.debug("extraction thinking trace: %s", thinking)  # reasoning-trace UI later
    return Extraction.model_validate_json(text)


def extract_observations(note: str, entry_id: str) -> list[Observation]:
    """Extract vitals/labs/ECG/symptoms, then keep only validated records."""
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        response = _chat(note, OBSERVATION_PROMPT, ObservationExtraction)
        text, _ = _text_and_thinking(response)
        try:
            extraction = ObservationExtraction.model_validate_json(text)
            break
        except ValidationError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Malformed observation output (attempt %d); retrying", attempt + 1)
            time.sleep(delay)
            delay *= 2
    return validate_observations(note, extraction, entry_id)


def extract_encounter(note: str, entry_id: str) -> Encounter:
    """Model-vocabulary extraction (comorbidity categories, admission reasons,
    categorical ECG, imaging, complaint text), keeping only verbatim evidence."""
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        response = _chat(note, ENCOUNTER_PROMPT, EncounterExtraction)
        text, _ = _text_and_thinking(response)
        try:
            extraction = EncounterExtraction.model_validate_json(text)
            break
        except ValidationError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Malformed encounter output (attempt %d); retrying", attempt + 1)
            time.sleep(delay)
            delay *= 2
    return validate_encounter(note, extraction, entry_id)


_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def _salvage_verbatim(candidate: str, note: str, min_ratio: float = 0.9) -> str | None:
    """Snap each sentence of an LLM excerpt to the closest sentence of the
    note, so stored text is always the note's own words (an LLM copy slip
    such as one changed word must not leak into the model's text inputs)."""
    note_sents = [x.strip() for x in _SENTENCE.split(note) if x.strip()]
    kept: list[str] = []
    for sent in (x.strip() for x in _SENTENCE.split(candidate) if x.strip()):
        best = max(note_sents, key=lambda n: difflib.SequenceMatcher(None, sent, n).ratio(),
                   default=None)
        if best and difflib.SequenceMatcher(None, sent, best).ratio() >= min_ratio \
                and best not in kept:
            kept.append(best)
    return " ".join(kept) or None


# Deterministic backstops (after the LLM, never instead of it): fill a field
# only when the LLM left it empty, from verified note text.
_ECG_RULES = [
    ("t_wave", "Inverted", r"t[- ]?wave inversion\w*|inverted t[- ]?waves?"),
    ("st_segment", "Elevation", r"st[- ]?(?:segment )?elevation"),
    ("st_segment", "Depression", r"st[- ]?(?:segment )?depression"),
    ("q_wave", "Pathological", r"patholog\w* q[- ]?waves?"),
    ("conduction_abnormality", "LBBB", r"\blbbb\b|left bundle branch block"),
    ("conduction_abnormality", "RBBB", r"\brbbb\b|right bundle branch block"),
    ("rhythm", "Atrial fibrillation", r"atrial fibrillation|a-?fib"),
    ("rhythm", "Normal sinus", r"normal sinus rhythm|\bnsr\b"),
    ("rhythm", "Sinus tachycardia", r"sinus tachycardia"),
    ("rhythm", "Sinus bradycardia", r"sinus bradycardia"),
]
_NEG = re.compile(r"\bno\b|\bwithout\b|\bnegative for\b|\babsent\b|\bdenie", re.I)
_COMORB_RULES = [
    ("Diabetes", r"diabet\w*|\bt2dm\b|\bdm2?\b"),
    ("Chronic kidney disease", r"chronic kidney disease|\bckd\b"),
    ("Peripheral vascular disease", r"peripheral arter\w* disease|peripheral vascular|\bpad\b|\bpvd\b|claudication"),
    ("Congestive heart failure", r"heart failure|\bchf\b|cardiomyopathy"),
    ("Cerebrovascular disease", r"\bstroke\b|\btia\b|cerebrovascular|\bcva\b"),
    ("Chronic pulmonary disease, including COPD", r"\bcopd\b|emphysema|chronic bronchitis"),
    ("Dementia", r"dementia|alzheimer"),
    ("Malignancy", r"cancer|malignan\w*|carcinoma|lymphoma|leukemia"),
    ("Peptic ulcer disease", r"peptic ulcer"),
]
_NOT_PATIENT = re.compile(r"father|mother|brother|sister|family|sibling|son\b|daughter", re.I)


def _ecg_backstop(e: EcgReading) -> None:
    for piece in re.split(r"[.;,]|\band\b", e.quote):
        if _NEG.search(piece):
            continue
        for field, value, pattern in _ECG_RULES:
            if getattr(e, field) is None and re.search(pattern, piece, re.I):
                setattr(e, field, value)


def _comorbidity_backstop(note: str, out: Encounter, entry_id: str) -> None:
    have = {c.value for c in out.comorbidities}
    for line in (x.strip(" -*\t") for x in note.splitlines()):
        if not line or _NEG.search(line) or _NOT_PATIENT.search(line) or len(line) > 160:
            continue
        for category, pattern in _COMORB_RULES:
            if category not in have and re.search(pattern, line, re.I):
                have.add(category)
                out.comorbidities.append(CodedItem(value=category, quote=line, entry_id=entry_id))
                logger.info("Comorbidity backstop added %s from %r", category, line[:60])


def validate_encounter(note: str, ex: EncounterExtraction, entry_id: str) -> Encounter:
    ok = lambda q: obs_catalogue.quote_in_note(q, note)  # noqa: E731
    out = Encounter()
    if ex.complaint_text:
        text = ex.complaint_text.strip() if ok(ex.complaint_text) else \
            _salvage_verbatim(ex.complaint_text, note)
        if text:
            out.complaints.append(ComplaintText(text=text, entry_id=entry_id))
        else:
            logger.info("Dropping complaint_text: no verbatim match in note")
    seen: set[str] = set()
    for c in ex.comorbidities:
        if ok(c.quote) and c.category not in seen:
            seen.add(c.category)
            out.comorbidities.append(CodedItem(value=c.category, quote=c.quote, entry_id=entry_id))
    seen = set()
    for r in ex.admission_reasons:
        if ok(r.quote) and r.reason not in seen:
            seen.add(r.reason)
            out.admission_reasons.append(CodedItem(value=r.reason, quote=r.quote, entry_id=entry_id))
    for e in ex.ecgs:
        if ok(e.quote):
            reading = EcgReading(entry_id=entry_id, **e.model_dump())
            _ecg_backstop(reading)
            out.ecgs.append(reading)
    for i in ex.imaging:
        if ok(i.quote):
            out.imaging.append(CodedItem(value=i.modality, quote=i.quote, entry_id=entry_id,
                                         time_hours=i.time_hours))
    _comorbidity_backstop(note, out, entry_id)
    dropped = max(0, len(ex.ecgs) - len(out.ecgs))
    if dropped:
        logger.info("Encounter extraction: %d items dropped (unverified quote or duplicate)", dropped)
    return out


def validate_observations(
    note: str, extraction: ObservationExtraction, entry_id: str
) -> list[Observation]:
    """Deterministic gate between the LLM and the model: verbatim quote,
    number present in the quote, unit convertible, value plausible."""
    kept: list[Observation] = []
    now = utcnow()
    for rec in extraction.observations:
        defn = obs_catalogue.BY_KEY[rec.key]
        if not obs_catalogue.quote_in_note(rec.quote, note):
            logger.info("Dropping %s: quote not verbatim in note: %r", rec.key, rec.quote[:80])
            continue
        if defn.kind == "boolean":
            if rec.present is None:
                logger.info("Dropping %s: finding without present flag", rec.key)
                continue
            value: bool | float = rec.present
        else:
            if rec.value is None:
                logger.info("Dropping %s: number without value", rec.key)
                continue
            if not obs_catalogue.number_in_quote(rec.value, rec.quote):
                logger.info("Dropping %s=%s: number not in quote %r", rec.key, rec.value, rec.quote[:80])
                continue
            converted = obs_catalogue.to_canonical(defn, rec.value, rec.unit)
            if converted is None:
                logger.info("Dropping %s=%s %s: unit/range check failed", rec.key, rec.value, rec.unit)
                continue
            value = round(converted, 4)
        kept.append(Observation(
            key=defn.key, label=defn.label, group=defn.group, unit=defn.unit,
            value=value, quote=rec.quote, entry_id=entry_id,
            time_hours=rec.time_hours, recorded_at=now,
        ))
    return kept


def _chat(note: str, system_prompt: str, schema: type[BaseModel]) -> cohere.V2ChatResponse:
    client = cohere.ClientV2()  # CO_API_KEY comes from the env loaded by config
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f'Clinical note:\n"""\n{note}\n"""'},
    ]
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        try:
            return client.chat(
                model=config.FAST_CHAT_MODEL,
                messages=messages,
                response_format={
                    "type": "json_object",
                    "json_schema": schema.model_json_schema(),
                },
                temperature=0.0,
                # Extraction is copy-and-classify work: reasoning adds minutes
                # and can exhaust the output budget before the JSON is written.
                thinking={"type": "disabled"},
            )
        except TooManyRequestsError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Cohere rate-limited; retrying in %.0fs", delay)
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


def _text_and_thinking(response: cohere.V2ChatResponse) -> tuple[str, str]:
    """The fast model emits thinking content blocks before the text block,
    so filter by block type instead of assuming an order."""
    blocks = response.message.content
    text = "".join(getattr(b, "text", "") for b in blocks if b.type == "text")
    thinking = "".join(
        getattr(b, "thinking", "") for b in blocks if b.type == "thinking"
    )
    return text, thinking
