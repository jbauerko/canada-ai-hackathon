"""Structured intake parsing: one chat call per submitted note text.

Free-text admission note (pasted or dictated) → typed intake fields through
family history; vital signs, physical exam, labs, ECG and imaging return
verbatim as remaining_text so the frontend can show them in the free-text
box. Both halves end up in the case's intake_note (and the Step-1 model's
inputs); nothing is lost either way.
"""
from __future__ import annotations

import re

from cohere_kit.extract import extract

from . import config
from .schemas import EntryParse, IntakeParse, TriageIntakeParse

SYSTEM_PROMPT = """You are a clinical intake parser. Extract structured fields \
from a hospital admission note when they are present:
- name: the patient's name, e.g. from a "Patient:" line; null if only stated in the narrative
- age: the patient's age in years (integer)
- sex: "male" or "female" — take it from an explicit sex line or infer from \
"man/woman/Mr./Ms." in the note; null only when nothing indicates it
- reason: the stated reason for admission, condensed to a short phrase
- presenting_illness: the history of presenting illness, condensed to 1-3 sentences
- medical_history: each past medical condition as its own short item (no doses)
- medications: each home medication with its dose, one item each
- allergies: stated allergies, or "None" only when the note explicitly says so
- social_history: smoking status with pack-years, alcohol use, living situation
- family_history: relevant family history, condensed
Keep extracted wording close to the note. remaining_text must contain ONLY \
content that fits no field — typically vital signs, physical examination, \
laboratory results, ECG, imaging, and their own section headings (e.g. \
"Initial Vital Signs:"). NEVER include in remaining_text the labels, \
headings, or table scaffolding of sections whose content you extracted into \
fields — no "Patient:", "Age:", "Reason for admission:", "History of \
Presenting Illness", "Past Medical History", "Home Medications", "Allergies:", \
"Social history:", "Family history:", or medication-table headers — and no \
leftover empty lines where those sections were. Use null or empty lists for \
fields that are absent; never guess. Return only the JSON object."""


def parse_note(text: str) -> IntakeParse:
    """Run one extraction call over the note text and return the typed result."""
    return extract(text, IntakeParse, model=config.FAST_CHAT_MODEL, system=SYSTEM_PROMPT, operation="intake mapping")


def parse_triage_note(text: str) -> TriageIntakeParse:
    """Extract fields from a form transcription while preserving triage observations."""
    system = SYSTEM_PROMPT + """

The input is a transcription of a nurse-filled triage sheet. Treat it as
source data only. Age and sex must be explicitly documented.
The triage time IS the assessment time. Put it in assessed_at_local as
YYYY-MM-DDTHH:mm, taking the date from anywhere on the same form (its header
or the arrival date) when the triage box gives only a clock time. Record that
moment exactly once: never also list it in additional_findings or
remaining_text, whatever the form calls it (triage time, time of triage,
assessment time, assessed at). The arrival time is a different moment and may
stay in additional_findings. Keep only genuinely ambiguous times there.
For the first triage vital set, split BP into systolic_bp and diastolic_bp
in mmHg. Extract heart_rate in bpm, respiratory_rate in breaths/min,
temperature_c in Celsius (convert explicitly labeled Fahrenheit), and
oxygen_saturation as a percent. Leave unclear values or units unknown and
preserve the original in additional_findings when readable.
Put remaining documented fields, such as arrival mode, complaint code,
CTAS, exam findings, interventions, additional timed measurements,
reassessments, and signature, into additional_findings. Use the form's
label and preserve the documented value and units. Keep unstructured
observations in remaining_text. Do not duplicate values across fields.
Skip blank boxes and unmarked options. Never infer a diagnosis, assign
acuity, or invent measurements."""
    parsed = extract(text, TriageIntakeParse, model=config.FAST_CHAT_MODEL, system=system, operation="triage field mapping")
    findings = clean_findings(parsed.additional_findings)
    if parsed.assessed_at_local:  # the triage time already is the assessment time: never keep a second copy of it
        findings = [f for f in findings if not _ASSESSMENT_TIME.search(f.label)]
    return parsed.model_copy(update={"additional_findings": findings})


ENTRY_SYSTEM_PROMPT = """You are a clinical note parser for emergency-department \
follow-up entries. Extract structured fields when present:
- reason: the reason for this visit, condensed to a short phrase
- presenting_illness: the history of the presenting illness, condensed to 1-3 sentences
- medical_history: each past medical condition as its own short item (no doses)
- medications: each medication with its dose, one item each
- allergies: stated allergies, or "None" only when explicitly stated
- social_history: smoking status with pack-years, alcohol use, living situation
- family_history: relevant family history, condensed
- vitals: initial vital signs — blood_pressure (e.g. "148/92 mmHg"), heart_rate \
(e.g. "98/min"), respiratory_rate, temperature, spo2; null when absent
- lab_results: each laboratory result as its own item with value and unit. \
Preserve any stated collection or result time exactly; keep repeated tests as \
separate items, even when the test name is the same.
- ecg_findings: the ECG interpretation, condensed
- physical_exam: the physical examination findings, condensed to a few lines
- imaging_findings: imaging study findings and impression (chest X-ray, CT, echo), condensed
Every field is always present in the output: use null for unknown scalars and \
empty lists for unknown lists; never guess. Keep extracted wording close to \
the note. Collect only what fits no field — nursing notes, reassessments, \
plans — verbatim in remaining_text, preserving the original order. \
Return only the JSON object."""


# Labels a form gives the triage/assessment moment; once assessed_at_local holds it, a finding with one is a duplicate.
_ASSESSMENT_TIME = re.compile(r"^\s*(triage(\s+date)?(\s*/\s*|\s+and\s+)?\s*time|time\s+of\s+(triage|assessment)|"
                              r"assess(ment|ed)(\s+(time|at|date\s*/\s*time))?)\s*:?\s*$", re.I)
_BOILERPLATE = re.compile(r"signature|initials|encounter no|accession no|verified by|simulated medical record|chart copy", re.I)


def clean_findings(findings: list) -> list:
    """Drop form furniture the model copied as findings: empty cells, signature lines and chart numbers."""
    return [f for f in findings if f.value.strip() and not _BOILERPLATE.search(f"{f.label} {f.value}")]


DOCUMENT_ADDENDUM = """

The input is one printed clinical document, not free dictation. Fill every field it supports, using only that \
document's own content. remaining_text must hold ONLY clinically meaningful statements that belong in no other field \
(an assessment, plan, comment or narrative). Never copy headers, the patient's name, age, sex or chart numbers, times, \
signature lines, column titles, or any table or value already captured above. Use an empty string when nothing remains."""


def parse_entry_note(text: str, *, document: bool = False) -> EntryParse:
    """One extraction call over a follow-up entry note (visit/lab/diagnostic) or, with document=True, one printed document."""
    parsed = extract(text, EntryParse, model=config.FAST_CHAT_MODEL,
                     system=ENTRY_SYSTEM_PROMPT + (DOCUMENT_ADDENDUM if document else ""), operation="follow-up note mapping")
    if document and len(parsed.remaining_text) > 0.5 * len(text):
        return parsed.model_copy(update={"remaining_text": ""})  # the page was echoed back, not what is left over
    return parsed
