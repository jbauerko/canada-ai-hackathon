"""Draft model-ready lab and ECG evidence from a clinical note, for the clinician to confirm.

The models only see labs and ECGs stored in the raw tables, and those are written only through
POST /cases/{id}/reviewed-evidence (a clinician confirms each value and its times). Typing a troponin series
from a note into that form is the slowest step of the demo. This module reads the note once with Cohere and
returns drafts in exactly the reviewed-evidence shape, so the form can be prefilled; nothing is saved here.

Guarantees, checked in code after the call (the schema already restricts names and findings to the model's
vocabulary):
- every draft carries a quote found verbatim in the note (`cohere_kit.grounding`);
- a lab value's digits appear in its quote, and its unit is the model's unit or a listed conversion of it;
- an ECG finding is kept only when the note states it; "no ST elevation" leaves st_segment unknown (it does not
  rule out depression), it never becomes "Normal";
- times are filled only from an explicit clock time on the presentation date, or hours after presentation.
Drafts that fail a check are returned in `rejected` with the reason, so the clinician sees what was skipped.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel

from cohere_kit.extract import extract
from cohere_kit.grounding import find_span

from . import config
from .hdn_schema import ECG_VALUES, LAB_UNITS

LabName = Literal[tuple(LAB_UNITS)]  # type: ignore[valid-type]

# note unit (casefolded) -> factor into the model's unit, per test
CONVERSIONS: dict[str, dict[str, float]] = {
    "High-sensitivity troponin I": {"ng/l": 1.0, "pg/ml": 1.0, "ng/ml": 1000.0, "ug/l": 1000.0, "µg/l": 1000.0},
    "creatinine": {"umol/l": 1.0, "µmol/l": 1.0, "mg/dl": 88.42},
    "glucose": {"mmol/l": 1.0, "mg/dl": 1 / 18.016},
    "haemoglobin": {"g/l": 1.0, "g/dl": 10.0},
    "potassium": {"mmol/l": 1.0, "meq/l": 1.0},
    "sodium": {"mmol/l": 1.0, "meq/l": 1.0},
    "urea": {"mmol/l": 1.0},
    "wbc": {"10^9/l": 1.0, "x10^9/l": 1.0, "×10^9/l": 1.0, "10*9/l": 1.0, "k/ul": 1.0, "10^3/ul": 1.0,
            "109/l": 1.0, "x109/l": 1.0, "×109/l": 1.0},  # the last three: superscript 9 after NFKC
}


def _unit_key(unit: str) -> str:
    """A unit in comparable form: NFKC folds the micro sign and Greek mu together and superscript digits to plain."""
    return unicodedata.normalize("NFKC", unit).casefold().replace(" ", "")


_FACTORS = {test: {_unit_key(unit): factor for unit, factor in units.items()} for test, units in CONVERSIONS.items()}

SYSTEM_PROMPT = f"""You extract laboratory results and ECG findings from one clinical note, for a clinician to
review. Respond with a JSON object matching the schema, nothing else.

labs: one entry per reported result value (a serial troponin gives one entry per draw). test_name must be one of
the listed tests (hs-TnI, high-sensitivity troponin I -> "High-sensitivity troponin I"; Hb, hemoglobin ->
"haemoglobin"; BUN is not urea in mmol/L unless stated). Skip tests that are not listed. value is the number as
written; unit is the unit as written in the note (null if none). quote is the shortest span copied exactly from
the note that contains the value. hours_after_presentation: set only when the note states the timing relative to
presentation or arrival (e.g. "at 3 h" -> 3, "initial"/"on arrival" -> 0); clock_time: "HH:MM" only when the note
gives a clock time for that result. Otherwise null.

ecgs: one entry per ECG described. Set a finding only when the note states it; otherwise null. Allowed values:
{"; ".join(f"{field}: {', '.join(values)}" for field, values in ECG_VALUES.items())}.
"No ST elevation" says nothing about depression: leave st_segment null unless the ST segment is described as
normal, elevated or depressed. "Sinus rhythm" at a normal rate is "Normal sinus". quote: the span copied exactly
from the note that describes the ECG. Timing fields as for labs."""


class _Lab(BaseModel):
    test_name: LabName
    value: float
    unit: str | None
    quote: str
    hours_after_presentation: float | None
    clock_time: str | None


class _Ecg(BaseModel):
    rhythm: Literal[ECG_VALUES["rhythm"]] | None  # type: ignore[valid-type]
    st_segment: Literal[ECG_VALUES["st_segment"]] | None  # type: ignore[valid-type]
    t_wave: Literal[ECG_VALUES["t_wave"]] | None  # type: ignore[valid-type]
    q_wave: Literal[ECG_VALUES["q_wave"]] | None  # type: ignore[valid-type]
    affected_region: Literal[ECG_VALUES["affected_region"]] | None  # type: ignore[valid-type]
    conduction_abnormality: Literal[ECG_VALUES["conduction_abnormality"]] | None  # type: ignore[valid-type]
    quote: str
    hours_after_presentation: float | None
    clock_time: str | None


class _Draft(BaseModel):
    labs: list[_Lab]
    ecgs: list[_Ecg]


class LabDraft(BaseModel):
    kind: Literal["lab"] = "lab"
    test_name: str
    value: float
    unit: str  # always the model's unit for the test
    note_value: str  # the value and unit as written, e.g. "0.342 ng/mL"
    quote: str
    collected_at: datetime | None  # null when the note gives no usable time; the clinician fills it


class EcgDraft(BaseModel):
    kind: Literal["ecg"] = "ecg"
    findings: dict[str, str]  # only the stated findings; omitted fields stay unknown
    quote: str
    performed_at: datetime | None


class Rejected(BaseModel):
    quote: str
    reason: str


class EvidenceDraft(BaseModel):
    labs: list[LabDraft]
    ecgs: list[EcgDraft]
    rejected: list[Rejected]
    model: str


_CLOCK = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def _when(hours: float | None, clock: str | None, presentation: datetime | None) -> datetime | None:
    if presentation is None:
        return None
    if hours is not None and 0 <= hours <= 72:
        return presentation + timedelta(hours=hours)
    match = _CLOCK.match(clock or "")
    if match:  # a clock time on the presentation date, in UTC like every stored time
        at = presentation.replace(hour=int(match[1]), minute=int(match[2]), second=0, microsecond=0)
        return at if at >= presentation else None
    return None


def _digits_in(value: float, text: str) -> bool:
    numbers = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))}
    return any(abs(n - value) < 1e-9 for n in numbers)


def draft(note: str, presentation_time: str | None) -> EvidenceDraft:
    presentation = (datetime.fromisoformat(presentation_time.replace("Z", "+00:00")).astimezone(timezone.utc)
                    if presentation_time else None)
    raw = extract(note, _Draft, model=config.FAST_CHAT_MODEL, system=SYSTEM_PROMPT,
                  operation="evidence drafting")
    labs, ecgs, rejected = [], [], []
    for lab in raw.labs:
        quote = find_span(lab.quote, note)
        if quote is None:
            rejected.append(Rejected(quote=lab.quote, reason="quote not found in the note"))
            continue
        if not _digits_in(lab.value, quote):
            rejected.append(Rejected(quote=quote, reason=f"value {lab.value:g} is not in the quote"))
            continue
        unit = (lab.unit or LAB_UNITS[lab.test_name]).strip()
        factor = _FACTORS.get(lab.test_name, {}).get(_unit_key(unit))
        if factor is None and _unit_key(unit) == _unit_key(LAB_UNITS[lab.test_name]):
            factor = 1.0
        if factor is None:
            rejected.append(Rejected(quote=quote, reason=f"{lab.test_name} in {unit} has no listed conversion"))
            continue
        labs.append(LabDraft(test_name=lab.test_name, value=lab.value if factor == 1 else round(lab.value * factor, 1),
                             unit=LAB_UNITS[lab.test_name], note_value=f"{lab.value:g} {unit}", quote=quote,
                             collected_at=_when(lab.hours_after_presentation, lab.clock_time, presentation)))
    for ecg in raw.ecgs:
        quote = find_span(ecg.quote, note)
        findings = {field: getattr(ecg, field) for field in ECG_VALUES if getattr(ecg, field) is not None}
        if quote is None or not findings:
            rejected.append(Rejected(quote=ecg.quote, reason="quote not found in the note" if quote is None
                                     else "no finding in the model's vocabulary"))
            continue
        ecgs.append(EcgDraft(findings=findings, quote=quote,
                             performed_at=_when(ecg.hours_after_presentation, ecg.clock_time, presentation)))
    return EvidenceDraft(labs=labs, ecgs=ecgs, rejected=rejected, model=config.FAST_CHAT_MODEL)
