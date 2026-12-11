"""Cohere-written one-line patient brief for the summary bar's ticker.

The deterministic factor list says WHAT is documented; this layer asks the fast chat model to say it as one
natural line for the top-of-board strip — age and sex included, so the bar's separate demographic indicators
can go. Like the guidance and driver-note layers, this is a separate presentation service: it decorates the
deterministic summary, it never replaces it, and the client keeps the deterministic line until the brief lands
(or forever, when the call fails).

Anti-hallucination — the brief is a CLOSED-WORLD text. The model receives only the patient's documented factors
(label plus recorded value) and age/sex, and the reply is machine-checked before it reaches the client:
- it must not name any tracked condition the patient does not have on record (the taxonomy is the whole
  vocabulary of possible risks; every factor has English fragments matched against the reply), and
- it must not invent numbers: every numeral in the reply must appear in the input.
A reply that fails either check is a hallucination and raises — it is never served.
"""
from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from cohere_kit.extract import extract
from pydantic import BaseModel

from . import config
from .factor_overview import AGE_FACTOR
from .optional_context import cached_context
from .schemas import RISK_FACTOR_LABELS

if TYPE_CHECKING:  # the case type without importing the store at module load
    from .schemas import PatientCase

MAX_WORDS = 40

SYSTEM_PROMPT = """You write the one-line patient brief for the top of a clinician's chart.
You receive the patient's age, sex, and the list of documented findings, each with its recorded detail.
Write ONE plain sentence fragment, at most {words} words, that opens with the age and sex (for example
"68-year-old man") and then describes the documented findings in natural clinical prose.
Rules:
- Use ONLY the documented findings given. Never add, infer or hint at any symptom, condition, habit,
  medication, test or family history that is not in the list.
- Keep every recorded detail truthful; never alter or invent numbers.
- No advice, no management steps, no mention of risk scores or models, no citations.
- Plain text only — no lists, no quotation marks.
Respond with a JSON object matching the given schema, nothing else.""".format(words=MAX_WORDS)

# English fragments that betray a mention of each tracked factor. The reply is lowercased before matching,
# so fragments cover the common inflections ("smok" catches smoker/smoking). Age is always allowed and has
# no fragments; AGE_FACTOR is excluded from the findings list because the age itself carries it.
FACTOR_FRAGMENTS: dict[str, tuple[str, ...]] = {
    "smoking": ("smok", "tobacco", "cigarette"),
    "diabetes": ("diabet",),
    "hypertension": ("hypertens", "blood pressure"),
    "hyperlipidemia": ("cholesterol", "hyperlipid", "lipid"),
    "family_history_cad": ("family history", "father", "mother", "brother", "sister", "coronary"),
    "prior_mi": ("infarct", "heart attack"),
    "obesity": ("obes", "overweight"),
    "ckd": ("kidney",),
    "alcohol_use": ("alcohol",),
}


class _Brief(BaseModel):
    text: str


def documented(case: "PatientCase") -> list[dict]:
    """The patient's present factors as payload rows: label plus recorded detail, age factored out."""
    rows = []
    for factor in case.risk_factors:
        if not factor.present or factor.key == AGE_FACTOR:
            continue
        row = {"finding": factor.label}
        if factor.value:
            row["detail"] = factor.value
        rows.append(row)
    return rows


def undocumented_mentions(text: str, present_keys, documented_text: str = "") -> list[str]:
    """Tracked factors the reply names that the patient does not have on record — the hallucination check.

    A fragment that the documented input itself contains is backed (a family history of "myocardial infarction
    at 58" may be restated without the patient having a prior MI)."""
    lowered = text.lower()
    documented_lower = documented_text.lower()
    if "family_history_cad" in present_keys:
        # "father had an MI" is the family history, not a prior MI: the MI words are backed by it.
        documented_lower += " infarct heart attack"
    mentioned = []
    for key in RISK_FACTOR_LABELS:
        if key in present_keys or key == AGE_FACTOR:
            continue
        if any(fragment in lowered and fragment not in documented_lower for fragment in FACTOR_FRAGMENTS.get(key, ())):
            mentioned.append(key)
    return mentioned


def unbacked_numbers(text: str, allowed_text: str) -> list[str]:
    """Numerals in the reply that appear nowhere in the input — invented quantities."""
    allowed = set(re.findall(r"\d+", allowed_text))
    return [token for token in re.findall(r"\d+", text) if token not in allowed]


def _age_sex_phrase(age: int | None, sex: str | None) -> str:
    """The deterministic opening: "68-year-old man", "40 years old", "Woman" or "Patient"."""
    noun = {"male": "man", "female": "woman"}.get(sex or "")
    if age is not None and noun:
        return f"{age}-year-old {noun}"
    if age is not None:
        return f"{age} years old"
    return noun.capitalize() if noun else "Patient"


# The fast model reasons before answering and its thinking counts against max_tokens: at the old cap of 500 a
# patient with several findings hit MAX_TOKENS (502) before writing a word. Measured live: ~600 tokens with a
# 512-token thinking budget, ~1000 unbounded. Turning thinking off is not an option: without it the model copied
# the prompt's example age ("68-year-old") instead of the patient's, which the number check rejects.
THINKING_BUDGET = 512
MAX_TOKENS = 2048


def _chat(payload: dict) -> _Brief:
    return extract(json.dumps(payload), _Brief, model=config.FAST_CHAT_MODEL,
                   system=SYSTEM_PROMPT, operation="patient brief", max_tokens=MAX_TOKENS,
                   thinking={"type": "enabled", "token_budget": THINKING_BUDGET})


def give(case: "PatientCase") -> str:
    """One Cohere call: the patient as one line. Returns canonical English; the client translates for display.

    Raises ValueError when the machine check catches a hallucination — a bad reply is a failure, never a
    silently swapped one."""
    findings = documented(case)
    payload = {"age": case.profile.age, "sex": case.profile.sex, "documented": findings}
    if not findings:
        # Nothing to describe beyond demographics; deterministic, no model call needed.
        return f"{_age_sex_phrase(case.profile.age, case.profile.sex)}."
    present = {factor.key for factor in case.risk_factors if factor.present}
    identity = [case.case_id, config.FAST_CHAT_MODEL, payload, sorted(present)]
    return cached_context("brief", identity, lambda: _generate(payload, present))


def _generate(payload: dict, present: set[str]) -> str:
    brief = _chat(payload).text.strip()
    if not brief:
        raise ValueError("empty brief")
    allowed_text = json.dumps(payload, ensure_ascii=False)
    mentioned = undocumented_mentions(brief, present, allowed_text)
    if mentioned:
        raise ValueError(f"brief mentions undocumented factors: {', '.join(mentioned)}")
    invented = unbacked_numbers(brief, allowed_text)
    if invented:
        raise ValueError(f"brief invents numbers absent from the record: {', '.join(invented)}")
    return brief
