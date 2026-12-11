"""Guideline context: what retrieved CCS/CAIC passages say about the
patient's documented risk factors.

This layer is context, NOT an explanation of the risk score. The score's
explanation stays deterministic (RiskAssessment.drivers, signed log-odds
contributions). The chat model never receives the score, CI, drivers, or
imputed fields — only demographics and present factors — so it cannot
restate or reinterpret them. Every citation is machine-validated verbatim
against the retrieved passage before the response leaves the API.
"""
from __future__ import annotations

import logging
import re
import time

import cohere
from cohere.errors import TooManyRequestsError
from pydantic import BaseModel, ValidationError

from . import config, rag
from .schemas import (
    Citation,
    Guidance,
    PatientCase,
    RISK_FACTOR_KEYS,
    RiskFactor,
)

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
FIRST_RETRY_DELAY = 2.0  # seconds; doubles per attempt

SYSTEM_PROMPT = """You are a clinical reference librarian preparing a short guideline-context card for a clinician.
You receive the patient's documented clinical facts and numbered passages retrieved from cardiovascular-society guideline documents.

Write a narrative of 3-6 sentences about what the retrieved passages say that is relevant to the patient's documented risk factors. Mark every statement grounded in a passage with a citation marker [n], where n is the 1-based index of that citation in your citations list.

Hard rules:
- Ground every guideline statement in a provided passage. Never invent guideline content.
- Do NOT mention risk scores, probabilities, risk levels, or confidence, and do NOT evaluate or estimate this patient's risk.
- You may restate the patient's documented facts (age, sex, conditions, values).
- Address the clinician, never the patient; do not give the patient direct instructions.
- Write the narrative in English only.
- Use [n] markers only for citations; write no other bracketed numbers in the narrative.
- Each statement's marker must reference the citation whose quote supports that statement; statements supported by different passages or rows must carry different marker numbers.
- citations, one per distinct passage you relied on, in the order first cited:
  - passage: the 1-based passage number of the passage you relied on
  - quote: a short contiguous excerpt copied EXACTLY, character for character, from that passage's text — a single unbroken span of roughly 5 to 15 words; never merge, elide, or paraphrase separate rows, bullets, or sentences
  - factor_key: the single documented patient factor the passage most directly addresses — one of smoking, diabetes, hypertension, hyperlipidemia, family_history_cad, prior_mi, obesity, ckd, age_over_65, alcohol_use — or null only when the passage addresses none of them specifically."""


class _RawCitation(BaseModel):
    passage: int
    quote: str
    factor_key: str | None = None


class _RawGuidance(BaseModel):
    narrative: str
    citations: list[_RawCitation]


class GuidanceRetrievalEmpty(Exception):
    """Retrieval found no guideline passages for the present factors."""


def give(case: PatientCase) -> Guidance:
    """Build the guideline-context card for a case's present factors."""
    present = [f for f in case.risk_factors if f.present]
    if present:
        factors_text = "; ".join(
            f"{f.label}: {f.value}" if f.value else f.label for f in present
        )
    else:
        factors_text = "cardiovascular risk factor modification and secondary prevention"
    query = f"cardiovascular guideline recommendations for: {factors_text}"
    passages = rag.retrieve(query, candidates=8, top_n=4)
    if not passages:
        raise GuidanceRetrievalEmpty(
            "no guideline passages retrieved for the patient's documented factors"
        )
    raw = _chat(_user_message(case, present, passages))
    citations, narrative = _validate(raw, passages)
    return Guidance(narrative=narrative, citations=citations, model=config.CHAT_MODEL)


def _user_message(
    case: PatientCase, present: list[RiskFactor], passages: list[dict]
) -> str:
    """Compact patient facts + numbered guideline passages. Deliberately
    excludes the risk score, CI, drivers, and imputed fields — the chat
    model must never see them."""
    facts: list[str] = []
    if case.profile.age is not None:
        facts.append(f"age {case.profile.age}")
    if case.profile.sex is not None:
        facts.append(str(case.profile.sex))
    lines = ["Patient facts:"]
    if facts:
        lines.append(", ".join(facts))
    lines.extend(
        f"{f.label}: {f.value}" if f.value else f.label for f in present
    )
    passage_blocks = [
        f"[P{n}] source: {p['source']}, section: {p['section']}\n{p['text']}"
        for n, p in enumerate(passages, start=1)
    ]
    return "\n".join(lines) + "\n\nGuideline passages:\n" + "\n\n".join(passage_blocks)


def _chat(user_message: str) -> _RawGuidance:
    """One JSON-schema-forced chat call; retry 429s like agent.py."""
    client = cohere.ClientV2()  # CO_API_KEY comes from the env loaded by config
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message},
    ]
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = client.chat(
                model=config.CHAT_MODEL,
                messages=messages,
                response_format={
                    "type": "json_object",
                    "json_schema": _RawGuidance.model_json_schema(),
                },
                temperature=0.0,
            )
            text, thinking = _text_and_thinking(response)
            logger.debug("guidance thinking trace: %s", thinking)
            return _RawGuidance.model_validate_json(text)
        except TooManyRequestsError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Cohere rate-limited; retrying in %.0fs", delay)
            time.sleep(delay)
            delay *= 2
        except ValidationError:
            # Transient serving quirk: a text block arrives instead of the
            # forced JSON. One fresh sample normally succeeds; the endpoint
            # still 502s if every attempt comes back malformed.
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Guidance model returned malformed JSON; retrying in %.0fs", delay)
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


def _text_and_thinking(response: cohere.V2ChatResponse) -> tuple[str, str]:
    """The chat model may emit thinking blocks before the text block,
    so filter by block type instead of assuming an order (mirrors agent.py)."""
    blocks = response.message.content
    text = "".join(getattr(b, "text", "") for b in blocks if b.type == "text")
    thinking = "".join(
        getattr(b, "thinking", "") for b in blocks if b.type == "thinking"
    )
    return text, thinking


def _validate(
    raw: _RawGuidance, passages: list[dict]
) -> tuple[list[Citation], str]:
    """Fabricated-citation guard: keep a citation only when its quote is a
    verbatim substring of the passage it names; renumber the narrative
    markers to match the kept citations."""
    kept: list[Citation] = []
    mapping: dict[int, int] = {}  # old 1-based citation index -> new index
    for i, c in enumerate(raw.citations, start=1):
        if not 1 <= c.passage <= len(passages):
            logger.warning(
                "Dropping citation %d: passage %d out of range", i, c.passage
            )
            continue
        q = c.quote.strip()
        p = passages[c.passage - 1]
        if not q or q not in p["text"]:
            logger.warning(
                "Dropping citation %d: quote not found verbatim in passage %d",
                i,
                c.passage,
            )
            continue
        mapping[i] = len(kept) + 1
        kept.append(
            Citation(
                factor_key=c.factor_key if c.factor_key in RISK_FACTOR_KEYS else None,
                quote=q,
                source=p["source"],
                section=p["section"],
                url=p["url"] or None,
            )
        )

    def _renumber(m: re.Match) -> str:
        new = mapping.get(int(m.group(1)))
        return f"[{new}]" if new is not None else ""

    narrative = re.sub(r"\[(\d+)\]", _renumber, raw.narrative)
    narrative = re.sub(r"  +", " ", narrative)  # collapse double spaces
    narrative = re.sub(r" +([,.;:!?])", r"\1", narrative)  # no space before punctuation
    return kept, narrative.strip()
