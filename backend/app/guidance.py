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

from cohere_kit.extract import extract
from cohere_kit.grounding import find_span
from pydantic import BaseModel

from . import config, rag
from .optional_context import persisted_context
from .schemas import (
    Citation,
    Guidance,
    PatientCase,
    RISK_FACTOR_KEYS,
    RiskFactor,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a clinical reference librarian preparing a short guideline-context card for a clinician.
You receive the patient's documented clinical facts and numbered passages retrieved from cardiovascular-society guideline documents.

Write a narrative of 3-6 sentences about what the retrieved passages say that is relevant to the patient's documented risk factors. Mark every statement grounded in a passage with a citation marker [n], where n is the 1-based index of that citation in your citations list.

Hard rules:
- Ground every guideline statement in a provided passage. Never invent guideline content.
- Do NOT mention risk scores, probabilities, risk levels, or confidence, and do NOT evaluate or estimate this patient's risk.
- You may restate the patient's documented facts (age, sex, conditions, values).
- Respect each fact's detail: do not apply a recommendation for a different status (e.g. smoking-cessation
  therapy for a former smoker who has quit, or a dose meant for a different kidney-function range).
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


def give(case: PatientCase, concern: str | None = None, store=None) -> Guidance:
    """Build the guideline-context card for a case's present factors."""
    present = [f for f in case.risk_factors if f.present]
    try:
        index_version = rag.CHUNKS_FILE.stat().st_mtime_ns
    except FileNotFoundError:
        index_version = None
    identity = [
        case.case_id, case.profile.age, case.profile.sex,
        [(factor.key, factor.label, factor.value) for factor in present],
        config.CHAT_MODEL, rag.EMBED_MODEL, rag.RERANK_MODEL, index_version, concern,
    ]
    return persisted_context(store, case.case_id, "guidance", identity, Guidance, lambda: _generate(case, present, concern))


def _generate(case: PatientCase, present: list[RiskFactor], concern: str | None = None) -> Guidance:
    if present:
        factors_text = "; ".join(
            f"{f.label}: {f.value}" if f.value else f.label for f in present
        )
    else:
        factors_text = "cardiovascular risk factor modification and secondary prevention"
    query = f"cardiovascular guideline recommendations for: {factors_text}"
    passages = rag.retrieve(query, top_n=4, spans=True)
    if not passages:
        raise GuidanceRetrievalEmpty(
            "no guideline passages retrieved for the patient's documented factors"
        )
    raw = _chat(_user_message(case, present, passages, concern))
    citations, narrative = _validate(raw, passages)
    return Guidance(narrative=narrative, citations=citations, model=config.CHAT_MODEL)


def _user_message(
    case: PatientCase, present: list[RiskFactor], passages: list[dict], concern: str | None = None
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
    if concern:
        # A clinician flagged this patient by hand; the model may address it but never treats it as a finding.
        lines.append(f"Clinician concern (flagged by hand, not a finding): {concern}")
    passage_blocks = [
        f"[P{n}] source: {p['source']}, section: {p['section']}\n{p['text']}"
        for n, p in enumerate(passages, start=1)
    ]
    return "\n".join(lines) + "\n\nGuideline passages:\n" + "\n\n".join(passage_blocks)


# Command A+ always reasons before answering, and its thinking tokens count against max_tokens: the old 1800-token
# cap was used up by thinking on real passages (finish_reason MAX_TOKENS -> 502). Bound the thinking instead and
# leave the answer its own room.
THINKING_BUDGET = 1536
ANSWER_TOKENS = 1800


def _chat(user_message: str) -> _RawGuidance:
    return extract(user_message, _RawGuidance, model=config.CHAT_MODEL,
                   system=SYSTEM_PROMPT, operation="guideline narrative",
                   max_tokens=THINKING_BUDGET + ANSWER_TOKENS,
                   thinking={"type": "enabled", "token_budget": THINKING_BUDGET})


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
        p = passages[c.passage - 1]
        quote = find_span(c.quote, p["text"])
        if quote is None:
            # The model paraphrased instead of copying. If one of Rerank's relevant spans of that passage
            # (verbatim by construction) carries most of the quote's words, the model was pointing at that span:
            # cite the span's own text. Otherwise the citation is dropped as before.
            quote = _matching_span(c.quote, p.get("spans") or [])
            if quote is not None:
                logger.info("Citation %d: quote paraphrased; using Rerank's verbatim span of passage %d",
                            i, c.passage)
        if quote is None:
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
                quote=quote,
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


_WORD = re.compile(r"[a-z0-9]+")
SPAN_OVERLAP = 0.7  # share of the quote's distinct words that must appear in the span


def _matching_span(quote: str, spans: list[dict]) -> str | None:
    words = set(_WORD.findall(quote.lower()))
    if len(words) < 3:
        return None
    for span in spans:
        if len(words & set(_WORD.findall(span["text"].lower()))) / len(words) >= SPAN_OVERLAP:
            return span["text"]
    return None


def _source_quote(quote: str, passage: str) -> str | None:
    """Return the original source span (kept for callers; see cohere_kit.grounding.find_span)."""
    return find_span(quote, passage)
