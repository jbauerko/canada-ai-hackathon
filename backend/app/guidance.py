"""Guideline-context card: RAG retrieval + one grounded Command+ call.

Per docs/api-contract.md, GET /cases/{case_id}/guidance returns guideline
context for the clinician — NOT an explanation of the score. The chat call
never receives the score, CI, drivers, or imputed fields, only demographics
and present risk factors, so it cannot restate or reinterpret them.

Every citation is machine-validated: the quote must be a verbatim substring
of the retrieved passage it names (a quote found in a different retrieved
passage is re-pointed to that passage — still no fabrication). Failed
citations are dropped, their markers removed, and the surviving markers
renumbered so they stay [1]..[k] in citation order. A citation cannot be
fabricated.
"""
from __future__ import annotations

import logging
import re
import time

import cohere
from cohere.errors import TooManyRequestsError
from pydantic import ValidationError

from . import config, rag
from .schemas import Citation, Guidance, GuidanceDraft, PatientCase

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
FIRST_RETRY_DELAY = 2.0  # seconds; doubles per attempt
TOP_N = 4  # top-4 passages ground the call (contract)
MIN_CITATIONS = 2  # expected validated citations before a one-shot retry

# Citation markers like [1], optionally eating the space before a dropped one.
_MARKER = re.compile(r"( ?)\[(\d+)\]")

SYSTEM_PROMPT = """You write a guideline-context card for the clinician treating this patient.
Output: one JSON object with "narrative" and "citations".

Narrative rules:
- A short paragraph or a few bullets of guideline context for the clinician, in English, addressing the clinician.
- EVERY guideline statement must end with its citation marker like [1] immediately after the claim it supports. Never write a guideline statement without a marker, and never write one you cannot ground in a provided passage.
- Weave guideline context around the patient's present risk factors — what the guidelines recommend for assessment and management — rather than restating the patient data.
- Never mention scores, probabilities, or risk levels. Never evaluate, estimate, or comment on the patient's risk.

Citation rules:
- citations[i-1] backs marker [i]: the narrative markers and the citations list must correspond exactly — same count, same order, no citation without a marker and no marker without a citation.
- quote: a verbatim substring of the cited passage, copied character-for-character.
- source and section: copied exactly from the passage metadata.
- factor_key: the tracked factor key the cited passage speaks to; prefer one of the patient's present factor keys when the passage addresses it (e.g. a smoking-cessation passage is "smoking"), and use null only for general context.
"""


def build(case: PatientCase) -> Guidance:
    """Retrieve passages for the present factors, run one grounded chat call,
    and machine-validate the citations.

    Raises ValueError when retrieval or the validated citations come back
    empty; propagates Cohere errors for the endpoint to translate.
    """
    query = _query(case)
    passages = rag.retrieve(query, top_n=TOP_N)
    if not passages:
        raise ValueError("no guideline passages retrieved")
    present_count = sum(1 for f in case.risk_factors if f.present)
    # A card should ground at least the present factors (or at least one
    # citation when few factors are present); a low validated yield is usually
    # a one-off malformed draft, so the chat call is retried once.
    expected = min(MIN_CITATIONS, max(1, present_count))
    draft = _chat(case, passages)
    narrative, citations = _finalize(draft, passages)
    if len(citations) < expected:
        logger.info(
            "Low citation yield (%d < %d); retrying the chat call once",
            len(citations), expected,
        )
        draft = _chat(case, passages)
        narrative, citations = _finalize(draft, passages)
    if not citations:
        raise ValueError("guidance produced no valid citations")
    return Guidance(narrative=narrative, citations=citations, model=config.CHAT_MODEL)


# ---------- retrieval query ----------

def _query(case: PatientCase) -> str:
    """One retrieval query built from the present factors; demographics only
    when no factor is (yet) present."""
    present = [f for f in case.risk_factors if f.present]
    parts = [f"{f.label}: {f.value}" if f.value else f.label for f in present]
    if not parts:
        age, sex = case.profile.age, case.profile.sex
        if age is not None and sex is not None:
            parts = [f"{age}-year-old {sex} patient"]
        elif age is not None:
            parts = [f"{age}-year-old patient"]
        elif sex is not None:
            parts = [f"{sex} patient"]
        if not parts:
            raise ValueError(
                "case has no present risk factors or demographics to retrieve for"
            )
    return "Canadian cardiovascular guideline context for: " + "; ".join(parts)


# ---------- grounded chat call ----------

def _chat(case: PatientCase, passages: list[dict]) -> GuidanceDraft:
    client = cohere.ClientV2()  # CO_API_KEY comes from the env loaded by config
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _user_content(case, passages)},
    ]
    delay = FIRST_RETRY_DELAY
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = client.chat(
                model=config.CHAT_MODEL,
                messages=messages,
                response_format={
                    "type": "json_object",
                    "json_schema": GuidanceDraft.model_json_schema(),
                },
                temperature=0.0,
            )
            text = "".join(
                getattr(b, "text", "") for b in response.message.content if b.type == "text"
            )
            return GuidanceDraft.model_validate_json(text)
        except TooManyRequestsError:
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Cohere rate-limited; retrying in %.0fs", delay)
        except ValidationError:
            # Reasoning models occasionally emit a non-JSON fragment even with
            # a forced schema; a retry has proven sufficient (verified live).
            if attempt == MAX_RETRIES:
                raise
            logger.warning("Malformed guidance output (attempt %d); retrying", attempt + 1)
        time.sleep(delay)
        delay *= 2
    raise AssertionError("unreachable")


def _user_content(case: PatientCase, passages: list[dict]) -> str:
    """Demographics + present factors (the only patient data) and passages."""
    lines = [
        "Patient demographics and present risk factors "
        "(the only patient data you receive):"
    ]
    demo = []
    if case.profile.age is not None:
        demo.append(f"{case.profile.age} years old")
    if case.profile.sex is not None:
        demo.append(case.profile.sex)
    lines.append("- " + (", ".join(demo) if demo else "demographics unavailable"))
    for f in case.risk_factors:
        if f.present:
            line = f"{f.label} (key: {f.key})"
            if f.value:
                line += f": {f.value}"
            lines.append(f"- {line}")
    lines.append("")
    lines.append("Guideline passages:")
    for i, p in enumerate(passages, start=1):
        lines.append(
            f"Passage {i} | source: {p['source']} | section: {p['section']} "
            f"| url: {p['url'] or 'none'}"
        )
        lines.append(p["text"])
        lines.append("")
    return "\n".join(lines)


# ---------- machine-validated citations ----------

def _locate(
    draft_citation: CitationDraft, passages: list[dict]
) -> tuple[dict, str] | tuple[None, None]:
    """Find the retrieved passage backing the citation's quote.

    The quote (as written, or stripped) must be an exact substring of the
    passage named by source/section; when it is not there but is verbatim in
    another retrieved passage, re-point to that passage. Returns the passage
    and the quote text that matched, or (None, None) when no retrieved
    passage contains the quote (fabricated).
    """
    candidates = [draft_citation.quote, draft_citation.quote.strip()]
    named = [
        p for p in passages
        if p["source"] == draft_citation.source and p["section"] == draft_citation.section
    ]
    unnamed = [p for p in passages if p not in named]
    for p in named + unnamed:
        for quote in candidates:
            if quote and quote in p["text"]:
                return p, quote
    return None, None


def _renumber(narrative: str, marker_map: dict[int, int | None]) -> str:
    """Rewrite markers per marker_map (old -> new, None = remove)."""
    def repl(match: re.Match) -> str:
        new = marker_map.get(int(match.group(2)))
        return f"{match.group(1)}[{new}]" if new is not None else ""
    return _MARKER.sub(repl, narrative)


def _finalize(
    draft: GuidanceDraft, passages: list[dict]
) -> tuple[str, list[Citation]]:
    """Validate every citation, drop failures and orphans, renumber markers."""
    kept: list[Citation] = []
    marker_of_old: dict[int, int | None] = {}
    for old, draft_citation in enumerate(draft.citations, start=1):
        passage, quote = _locate(draft_citation, passages)
        if passage is None:
            marker_of_old[old] = None
            logger.info(
                "Dropping fabricated citation %d: %r", old, draft_citation.quote[:80]
            )
            continue
        marker_of_old[old] = len(kept) + 1
        kept.append(
            Citation(
                factor_key=draft_citation.factor_key,
                quote=quote,
                source=passage["source"],
                section=passage["section"],
                url=passage["url"] or None,
            )
        )
    narrative = _renumber(draft.narrative, marker_of_old)

    # Orphaned citations (their marker never appears in the narrative) back
    # nothing and are dropped too; one more renumbering pass fixes the rest.
    orphan_map: dict[int, int | None] = {}
    survivors: list[Citation] = []
    for marker, citation in enumerate(kept, start=1):
        if f"[{marker}]" in narrative:
            orphan_map[marker] = len(survivors) + 1
            survivors.append(citation)
        else:
            orphan_map[marker] = None
            logger.info("Dropping orphaned citation for missing marker [%d]", marker)
    narrative = _renumber(narrative, orphan_map)
    return narrative, survivors
