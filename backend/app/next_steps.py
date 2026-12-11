"""Guideline-based next steps: what the retrieved CCS/ACC treatment and
follow-up passages say the clinician should do next for this patient.

Like guidance.py, this layer is context, NOT an explanation of the risk
score. The chat model never receives the score, CI, drivers, or imputed
fields — only demographics and present factors — so it cannot restate or
reinterpret them. Every citation is machine-validated verbatim against the
retrieved passage before the response leaves the API; a step whose citation
fails validation keeps its clinical text and loses the citation.
"""
from __future__ import annotations

import logging

from typing import Literal

from cohere_kit.extract import extract
from cohere_kit.grounding import find_span
from pydantic import BaseModel

from . import config, rag
from .guidance import _matching_span
from .optional_context import persisted_context
from .schemas import (
    Citation,
    NextStep,
    NextSteps,
    PatientCase,
    RISK_FACTOR_KEYS,
    RiskFactor,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a clinical assistant preparing a short "next steps" checklist for the clinician treating this patient.
You receive the patient's documented clinical facts and numbered passages retrieved from cardiovascular-society treatment and follow-up guideline documents.

Propose 4 to 6 concrete next steps in this patient's care: treatments to start or adjust (medication), tests and follow-up to order (follow_up), and lifestyle counselling (lifestyle). Every step must be grounded in the provided passages.

Hard rules:
- Ground every step in a provided passage. Never invent guideline content.
- Do NOT mention risk scores, probabilities, risk levels, or confidence, and do NOT evaluate or estimate this patient's risk.
- You may restate the patient's documented facts (age, sex, conditions, values).
- Respect each fact's detail: do not recommend something for a different status (e.g. smoking-cessation therapy for a former smoker who has quit, or a dose meant for a different kidney-function range).
- Address the clinician, never the patient; do not give the patient direct instructions.
- Write action, detail, and rationale in English only.
- action: a short imperative, e.g. "Initiate moderate-intensity statin therapy".
- detail: the target / dosing / timing when the passages state one, else null.
- rationale: one or two clinician-facing sentences on why this step fits this patient.
- priority: "high" when a passage gives a strong, specific recommendation for this patient's documented state; "moderate" for a standard recommendation; "routine" for general follow-up.
- factor_key: the single documented patient factor the step most directly addresses — one of smoking, diabetes, hypertension, hyperlipidemia, family_history_cad, prior_mi, obesity, ckd, age_over_65, alcohol_use — or null when the step is general.
- citation, for every step: passage is the 1-based passage number you relied on; quote is a short contiguous excerpt copied EXACTLY, character for character, from that passage — a single unbroken span of roughly 5 to 15 words; never merge, elide, or paraphrase separate rows, bullets, or sentences.
- Order the steps most important first within each category."""


class _RawCitation(BaseModel):
    passage: int
    quote: str


class _RawStep(BaseModel):
    category: Literal["medication", "follow_up", "lifestyle"]
    priority: Literal["high", "moderate", "routine"]
    action: str
    detail: str | None = None
    rationale: str
    factor_key: str | None = None
    citation: _RawCitation | None = None


class _RawNextSteps(BaseModel):
    steps: list[_RawStep]


class NextStepsRetrievalEmpty(Exception):
    """Retrieval found no guideline passages for the present factors."""


def give(case: PatientCase, store=None) -> NextSteps:
    """Build the next-steps checklist for a case's present factors."""
    present = [f for f in case.risk_factors if f.present]
    try:
        index_version = rag.CHUNKS_FILE.stat().st_mtime_ns
    except FileNotFoundError:
        index_version = None
    identity = [
        case.case_id, case.profile.age, case.profile.sex,
        [(factor.key, factor.label, factor.value) for factor in present],
        config.CHAT_MODEL, rag.EMBED_MODEL, rag.RERANK_MODEL, index_version,
    ]
    return persisted_context(store, case.case_id, "next_steps", identity, NextSteps, lambda: _generate(case, present))


def _generate(case: PatientCase, present: list[RiskFactor]) -> NextSteps:
    if present:
        factors_text = "; ".join(
            f"{f.label}: {f.value}" if f.value else f.label for f in present
        )
    else:
        factors_text = "cardiovascular risk factor modification and secondary prevention"
    query = f"treatment and follow-up recommendations for: {factors_text}"
    passages = rag.retrieve(query, top_n=4, purpose="treatment_followup", spans=True)
    if not passages:
        raise NextStepsRetrievalEmpty(
            "no treatment guideline passages retrieved for the patient's documented factors"
        )
    raw = extract(
        _user_message(case, present, passages),
        _RawNextSteps,
        model=config.CHAT_MODEL,
        system=SYSTEM_PROMPT,
        operation="next steps",
        max_tokens=THINKING_BUDGET + ANSWER_TOKENS,
        thinking={"type": "enabled", "token_budget": THINKING_BUDGET},
    )
    return _finalize(raw, passages)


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


# Command A+ reasons before answering; bound the thinking so the answer
# keeps its own token room, and keep the whole call inside the optional-context
# request budget (same lesson as guidance.py).
THINKING_BUDGET = 1024
ANSWER_TOKENS = 1800


def _finalize(raw: _RawNextSteps, passages: list[dict]) -> NextSteps:
    """Machine-validate every step's citation against its named passage; a
    failed citation drops (the step keeps its clinical text, ungrounded),
    malformed steps drop whole."""
    steps: list[NextStep] = []
    for raw_step in raw.steps:
        action = raw_step.action.strip()
        rationale = raw_step.rationale.strip()
        if not action or not rationale:
            logger.warning("Dropping next step without action/rationale: %r", action)
            continue
        citation = _validate_citation(raw_step.citation, passages, len(steps) + 1)
        steps.append(
            NextStep(
                id=f"step-{len(steps) + 1}",
                category=raw_step.category,
                priority=raw_step.priority,
                action=action,
                detail=(raw_step.detail or "").strip() or None,
                rationale=rationale,
                factor_key=(raw_step.factor_key if raw_step.factor_key in RISK_FACTOR_KEYS else None),
                citation=citation,
            )
        )
    if not steps:
        raise ValueError("the model produced no usable next steps")
    return NextSteps(steps=steps, model=config.CHAT_MODEL)


def _validate_citation(
    raw_citation: _RawCitation | None, passages: list[dict], step_number: int
) -> Citation | None:
    """The step's citation, kept only when its quote is a verbatim substring
    of the passage it names (with the same paraphrase fallback guidance.py
    uses: a Rerank span that carries most of the quote's words counts)."""
    if raw_citation is None:
        return None
    if not 1 <= raw_citation.passage <= len(passages):
        logger.warning("Step %d: citation passage %d out of range", step_number, raw_citation.passage)
        return None
    p = passages[raw_citation.passage - 1]
    quote = find_span(raw_citation.quote, p["text"])
    if quote is None:
        # The model paraphrased instead of copying: if one of Rerank's
        # relevant spans of that passage carries most of the quote's words,
        # cite the span's own verbatim text.
        quote = _matching_span(raw_citation.quote, p.get("spans") or [])
        if quote is not None:
            logger.info("Step %d: quote paraphrased; using Rerank's verbatim span", step_number)
    if quote is None:
        logger.warning(
            "Step %d: citation quote not found verbatim in passage %d",
            step_number, raw_citation.passage,
        )
        return None
    return Citation(
        quote=quote,
        source=p["source"],
        section=p["section"],
        url=p["url"] or None,
    )
