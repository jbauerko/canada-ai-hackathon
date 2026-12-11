"""Author ten fully fleshed demo patients with Cohere (three with an MI, seven without) and load them into a demo database.

Every patient is fictional. Each starts from a fixed clinical brief below (age, sex, story, and the features that
must be present, such as a first troponin under the 99th-percentile limit that then rises). Cohere writes the whole
record under a strict JSON schema: complaint, triage note, risk factors with verbatim quotes, vitals, ECGs, labs
with collection and result times, imaging orders, and the clinicians' notes through the first 6 hours.

Timestamps are validated, not trusted. A record is rejected and sent back to the model with the exact problems until it
passes: first vitals at arrival, first ECG within 20 minutes, troponin first drawn within the hour and repeated at
least an hour apart, every result back after a realistic turnaround and inside the 6-hour window, notes in order and
never before the result or tracing they describe, and values inside physiological limits. The troponin pattern has to
match the brief (rising, flat-high, normal, or not ordered). Risk factor quotes must be verbatim from the triage note.

Authored records are cached in backend/data/demo_patients/ so re-running costs nothing; --regenerate asks Cohere again.
The outcome label (which three have an MI) is written to a labels file, never to the database.

From backend/:
  .venv/bin/python scripts/make_cohere_patients.py --rebuild
  .venv/bin/python scripts/score_patients.py --db data/demo.sqlite3 --source demo_cohere \\
      --labels-dir <labels dir printed below> --as-of 0 0.25 ... 6
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import uuid
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app import config, ml_tool  # noqa: E402  (loads backend/.env, so CO_API_KEY reaches the Cohere client)
from app.case_store import CaseStore, default_risk_factors  # noqa: E402
from app.hdn_schema import (  # noqa: E402
    ADMISSION_REASONS, COMORBIDITIES, ECG_VALUES, IMAGING_MODALITIES, LAB_UNITS, VITAL_UNITS, RawRecord)
from app.importer import NAMESPACE  # noqa: E402
from app.schemas import (  # noqa: E402
    Entry, EntryType, PatientCase, PatientProfile, RISK_FACTOR_KEYS, RISK_FACTOR_LABELS, utcnow)
from pydantic import BaseModel  # noqa: E402

import cohere  # noqa: E402
from cohere.errors import TooManyRequestsError  # noqa: E402

SOURCE = "demo_cohere"
CACHE = BACKEND / "data" / "demo_patients"
DEFAULT_DB = BACKEND / "data" / "demo.sqlite3"
DEFAULT_LABELS = BACKEND / "model" / "output" / "demo_labels"
WINDOW = 6.0
TROPONIN = "High-sensitivity troponin I"
URL_99 = 26.0  # the assay's 99th-percentile upper reference limit, ng/L

Comorbidity = Literal[COMORBIDITIES]  # type: ignore[valid-type]
Reason = Literal[ADMISSION_REASONS]  # type: ignore[valid-type]
Modality = Literal[IMAGING_MODALITIES]  # type: ignore[valid-type]
LabName = Literal[tuple(LAB_UNITS)]  # type: ignore[valid-type]
FactorKey = Literal[RISK_FACTOR_KEYS]  # type: ignore[valid-type]
Rhythm = Literal[ECG_VALUES["rhythm"]]  # type: ignore[valid-type]
StSegment = Literal[ECG_VALUES["st_segment"]]  # type: ignore[valid-type]
TWave = Literal[ECG_VALUES["t_wave"]]  # type: ignore[valid-type]
QWave = Literal[ECG_VALUES["q_wave"]]  # type: ignore[valid-type]
Region = Literal[ECG_VALUES["affected_region"]]  # type: ignore[valid-type]
Conduction = Literal[ECG_VALUES["conduction_abnormality"]]  # type: ignore[valid-type]


class VitalSet(BaseModel):
    hours: float
    hr: float
    sbp: float
    dbp: float
    respiratory_rate: float
    temperature: float


class EcgRead(BaseModel):
    hours: float
    rhythm: Rhythm
    st_segment: StSegment
    t_wave: TWave
    q_wave: QWave
    affected_region: Region
    conduction_abnormality: Conduction


class LabResult(BaseModel):
    test_name: LabName
    value: float
    collected_hours: float
    resulted_hours: float


class ImagingOrder(BaseModel):
    modality: Modality
    hours: float


class ClinicalNote(BaseModel):
    hours: float
    type: Literal["visit", "lab", "diagnostic"]
    title: str
    content: str


class FactorStatement(BaseModel):
    key: FactorKey
    present: bool
    value: str | None
    quote: str | None  # verbatim from the triage note: the evidence for present=true, or the explicit denial


class AuthoredPatient(BaseModel):
    name: str
    age: int
    sex: Literal["male", "female"]
    hospital_num: int
    complaint_text: str
    admission_reason: Reason
    comorbidities: list[Comorbidity]
    triage_note: str
    risk_factors: list[FactorStatement]
    vitals: list[VitalSet]
    ecgs: list[EcgRead]
    labs: list[LabResult]
    imaging: list[ImagingOrder]
    notes: list[ClinicalNote]


@dataclass(frozen=True)
class Brief:
    slug: str
    mi: bool
    age: int
    sex: str
    hospital: int
    arrival: str  # UTC arrival at the emergency department
    story: str
    trop: str  # rising | flat_high | normal | none
    ecg: str | None  # a required finding, written "field=Value", or None
    require: tuple[str, ...] = ()  # comorbidities that must be on the list
    ecg_optional: bool = False


BRIEFS = (
    Brief("stemi-inferior", True, 58, "male", 1, "2026-12-08T07:42:00Z",
          "Classic inferior STEMI. Two hours of crushing central chest pressure radiating to the jaw and left arm, with "
          "sweating and nausea, started while shovelling snow. Current smoker, treated hypertension, high cholesterol, father "
          "had a heart attack at 54. ECG shows inferior ST elevation. Troponin is already above the limit at the first draw "
          "and climbs steeply. The team activates the cath lab.",
          "rising", "st_segment=Elevation", ()),
    Brief("nstemi-atypical-diabetic", True, 71, "female", 3, "2026-12-08T13:15:00Z",
          "NSTEMI with an atypical presentation in a woman with type 2 diabetes. Two days of unusual tiredness, breathlessness "
          "on stairs, nausea and an aching jaw, but no real chest pain. ECG shows only lateral ST depression and nonspecific "
          "changes. First troponin is just above the limit and then rises. Hypertensive, former smoker.",
          "rising", None, ("Diabetes",)),
    Brief("nstemi-early-troponin", True, 64, "male", 5, "2026-12-08T22:30:00Z",
          "NSTEMI where the early data look reassuring. Three days of chest pressure on exertion, now constant for 90 minutes. "
          "The first ECG is normal and the FIRST troponin is below the 26 ng/L limit. A repeat ECG about three hours in shows "
          "anterior T-wave inversion and the repeat troponins rise well above the limit. Overweight, hyperlipidemia.",
          "rising", "t_wave=Inverted", ()),
    Brief("costochondritis", False, 52, "female", 2, "2026-12-09T09:05:00Z",
          "Chest wall pain. Sharp left-sided chest pain for a day after a bad cough and moving boxes, worse on deep breathing "
          "and pressing on the ribs, no sweating or breathlessness. Normal ECG, normal troponin on two draws, reassured and "
          "discharged with analgesia.",
          "normal", None, ()),
    Brief("reflux-chest-pain", False, 47, "male", 4, "2026-12-09T19:40:00Z",
          "Reflux mimicking cardiac pain. Burning retrosternal pain after a large spicy dinner, relieved by antacids, worse "
          "lying flat, no exertional pattern. Overweight, drinks alcohol most days. Normal ECG, normal troponin, improves with "
          "an antacid and a proton-pump inhibitor.",
          "normal", None, ()),
    Brief("ckd-chronic-troponin", False, 78, "male", 1, "2026-12-09T03:20:00Z",
          "Breathlessness with a chronically raised troponin and no MI. Worsening shortness of breath for a week in a man with "
          "chronic kidney disease, heart failure and diabetes. ECG shows LBBB (known, old). Troponin is persistently above the "
          "limit but FLAT across draws (changes under 15 percent), creatinine is high. Treated as decompensated heart failure "
          "with chronic myocardial injury.",
          "flat_high", None, ("Chronic kidney disease", "Congestive heart failure", "Diabetes")),
    Brief("heart-failure", False, 73, "female", 3, "2026-12-09T15:55:00Z",
          "Decompensated heart failure. Progressive leg swelling, orthopnoea and breathlessness over ten days after running out "
          "of her diuretic. ECG shows atrial fibrillation with a controlled rate. Troponin normal. Chest X-ray with pulmonary "
          "congestion and a bedside echo. Improves with IV diuretic.",
          "normal", None, ("Congestive heart failure",)),
    Brief("pneumonia", False, 45, "male", 2, "2026-12-10T06:10:00Z",
          "Community-acquired pneumonia. Three days of productive cough, fever and pleuritic right-sided chest pain. Febrile, "
          "tachycardic, raised white count. Chest X-ray with right lower lobe consolidation. No troponin was sent because "
          "the picture was clearly respiratory.",
          "none", None, (), True),
    Brief("urinary-delirium", False, 81, "female", 5, "2026-12-10T11:25:00Z",
          "Delirium from a urinary tract infection in a woman with dementia, sent from a nursing home with new confusion, "
          "poor intake and a low-grade fever. No chest pain or breathlessness. Mildly raised creatinine and white count. No "
          "troponin was sent.",
          "none", None, ("Dementia",), True),
    Brief("afib-rvr", False, 39, "female", 4, "2026-12-10T17:50:00Z",
          "New atrial fibrillation with a fast ventricular rate. Sudden palpitations and lightheadedness for three hours after "
          "heavy caffeine and little sleep, no chest pain. ECG shows atrial fibrillation. Heart rate near 150 on arrival "
          "settles after rate control over the next hours. Troponin normal.",
          "normal", "rhythm=Atrial fibrillation", ()),
)
assert sum(b.mi for b in BRIEFS) == 3 and len(BRIEFS) == 10


# ---------------------------------------------------------------------------------------------------- validation
VITAL_LIMITS = {"hr": (30, 200), "sbp": (60, 240), "dbp": (30, 140), "respiratory_rate": (8, 40), "temperature": (34, 41.5)}
LAB_LIMITS = {TROPONIN: (0.5, 50000), "creatinine": (30, 700), "urea": (1, 45), "glucose": (2, 35), "potassium": (2.5, 7.5),
              "sodium": (115, 160), "wbc": (1, 40), "haemoglobin": (50, 200)}
PANEL = ("creatinine", "urea", "glucose", "potassium", "sodium", "wbc", "haemoglobin")


def problems(a: AuthoredPatient, b: Brief) -> list[str]:
    """Everything wrong with an authored record, as sentences the model can act on. Empty means it passes."""
    bad: list[str] = []
    if (a.age, a.sex, a.hospital_num) != (b.age, b.sex, b.hospital):
        bad.append(f"age, sex and hospital_num must be exactly {b.age}, {b.sex}, {b.hospital}")
    for need in b.require:
        if need not in a.comorbidities:
            bad.append(f"comorbidities must include {need!r}")
    if len(set(a.comorbidities)) != len(a.comorbidities):
        bad.append("comorbidities contains duplicates")

    # vitals: triage set at arrival, then spaced sets
    vitals = a.vitals
    if len(vitals) < 3:
        bad.append("give at least 3 vital sign sets")
    if vitals and vitals[0].hours != 0:
        bad.append("the first vital sign set must be at hours 0 (triage, on arrival)")
    for earlier, later in zip(vitals, vitals[1:]):
        if later.hours < earlier.hours + 0.25:
            bad.append(f"vital sign sets must be in time order and at least 0.25 h apart (see hours {earlier.hours}, {later.hours})")
    for v in vitals:
        if not 0 <= v.hours <= WINDOW:
            bad.append(f"vital sign hours {v.hours} must lie within 0 to {WINDOW}")
        for name, (lo, hi) in VITAL_LIMITS.items():
            if not lo <= getattr(v, name) <= hi:
                bad.append(f"{name} {getattr(v, name)} at hour {v.hours} is outside {lo} to {hi}")

    # ECG
    ecgs = sorted(a.ecgs, key=lambda e: e.hours)
    if not ecgs and not b.ecg_optional:
        bad.append("an ECG is required")
    if ecgs and not 0.05 <= ecgs[0].hours <= 0.34:
        bad.append("the first ECG must be done within 20 minutes of arrival: hours between 0.05 and 0.33")
    for earlier, later in zip(ecgs, ecgs[1:]):
        if later.hours < earlier.hours + 0.5:
            bad.append("repeat ECGs must be at least 0.5 h apart")
    if any(e.hours > WINDOW for e in ecgs):
        bad.append(f"ECG hours must be within {WINDOW}")
    if b.ecg:
        field, value = b.ecg.split("=")
        if not any(getattr(e, field) == value for e in ecgs):
            bad.append(f"at least one ECG must have {field} = {value!r}")

    # labs
    for lab in a.labs:
        lo, hi = LAB_LIMITS[lab.test_name]
        turnaround = lab.resulted_hours - lab.collected_hours
        floor, ceil = (0.4, 1.5) if lab.test_name == TROPONIN else (0.2, 1.5)
        if not lo <= lab.value <= hi:
            bad.append(f"{lab.test_name} {lab.value} is outside {lo} to {hi}")
        if lab.collected_hours < 0.1 or lab.resulted_hours > WINDOW:
            bad.append(f"{lab.test_name} collected at {lab.collected_hours}, resulted {lab.resulted_hours}: collection must be at or after 0.1 h and the result by hour {WINDOW}")
        if not floor <= turnaround <= ceil:
            bad.append(f"{lab.test_name} result turnaround is {turnaround:.2f} h; it must be {floor} to {ceil} h after collection")
    first_bloods = min((l.collected_hours for l in a.labs), default=None)
    if first_bloods is not None and first_bloods > 1.0:
        bad.append("the first blood draw must be within 1 hour of arrival")
    missing = [t for t in PANEL if not any(l.test_name == t for l in a.labs)]
    if missing:
        bad.append(f"include an admission panel with {', '.join(missing)}")

    # troponin pattern
    trop = sorted((l for l in a.labs if l.test_name == TROPONIN), key=lambda l: l.collected_hours)
    values = [l.value for l in trop]
    if b.trop == "none":
        if trop:
            bad.append("no troponin was sent for this patient: omit all troponin results")
    else:
        if not trop:
            bad.append("troponin results are required")
        elif trop[0].collected_hours > 1.0:
            bad.append("the first troponin must be drawn within 1 hour of arrival")
        for earlier, later in zip(trop, trop[1:]):
            if later.collected_hours < earlier.collected_hours + 1.0:
                bad.append("troponin draws must be at least 1 hour apart")
        if len(trop) < 2:
            bad.append("at least two troponin draws are required")
        elif b.trop == "rising":
            if len(trop) < 3 or not all(y > x for x, y in zip(values, values[1:])) or values[-1] < 1.5 * values[0] or max(values) < 2 * URL_99:
                bad.append(f"troponin must rise on every draw (at least 3 draws), end at 1.5x the first or more, and peak at 52 ng/L or higher; got {values}")
            if b.slug == "nstemi-early-troponin" and not values[0] < URL_99:
                bad.append("the first troponin must be below 26 ng/L")
            if b.slug in ("stemi-inferior", "nstemi-atypical-diabetic") and not values[0] > URL_99 * 0.9:
                bad.append("the first troponin must be near or above 26 ng/L")
        elif b.trop == "flat_high":
            if not (min(values) > URL_99 and max(values) <= 1.15 * min(values)):
                bad.append(f"troponin must stay above 26 ng/L and flat (max within 15 percent of min); got {values}")
        elif b.trop == "normal":
            if not max(values) <= 20:
                bad.append(f"every troponin must be 20 ng/L or lower; got {values}")

    # imaging and notes
    for order in a.imaging:
        if not 0.2 <= order.hours <= WINDOW:
            bad.append(f"imaging hours {order.hours} must be within 0.2 to {WINDOW}")
    notes = a.notes
    if len(notes) < 3:
        bad.append("write at least 3 follow-up notes after the triage note")
    for earlier, later in zip(notes, notes[1:]):
        if later.hours < earlier.hours:
            bad.append("notes must be in time order")
    result_times = [l.resulted_hours for l in a.labs]
    tracing_times = [e.hours for e in ecgs] + [i.hours for i in a.imaging]
    for n in notes:
        if not 0 < n.hours <= WINDOW:
            bad.append(f"note {n.title!r} hours {n.hours} must be within (0, {WINDOW}]")
        if n.type == "lab" and (not result_times or n.hours < min(result_times)):
            bad.append(f"lab note {n.title!r} cannot come before the first lab result is back")
        if n.type == "diagnostic" and (not tracing_times or n.hours < min(tracing_times)):
            bad.append(f"diagnostic note {n.title!r} cannot come before the first ECG or imaging")
    if notes and notes[0].hours < 0.2:
        bad.append("the first follow-up note must be at 0.2 h or later")

    # risk factors: complete, quoted verbatim, consistent with the structured list
    statements = {s.key: s for s in a.risk_factors}
    if set(statements) != set(RISK_FACTOR_KEYS) - {"age_over_65"} or len(a.risk_factors) != len(statements):
        bad.append("risk_factors must have exactly one entry for each key except age_over_65: " +
                   ", ".join(k for k in RISK_FACTOR_KEYS if k != "age_over_65"))
    for s in a.risk_factors:
        if s.present and not s.quote:
            bad.append(f"risk factor {s.key} is present but has no quote")
        if s.quote and s.quote not in a.triage_note:
            bad.append(f"risk factor {s.key}: quote {s.quote!r} is not a verbatim substring of the triage note")
    for key, comorbidity in (("diabetes", "Diabetes"), ("ckd", "Chronic kidney disease")):
        s = statements.get(key)
        if s and s.present != (comorbidity in a.comorbidities):
            bad.append(f"risk factor {key} and the comorbidity {comorbidity!r} must agree")
    if not re.search(rf"\b{a.age}[- ]year[- ]old\b", a.triage_note):
        bad.append(f"the triage note must state the age as '{a.age}-year-old'")
    return bad


# ------------------------------------------------------------------------------------------------------ Cohere
SYSTEM = """You write one fully fictional emergency department patient for a demo of a time-aware heart attack risk tool.
No real person is involved. Return ONLY a JSON object matching the schema.

Be clinically realistic and internally consistent. Every time is in HOURS after arrival at the emergency department
(arrival = 0), within the first 6 hours. Typical flow: triage vitals and a nurse's triage note at 0; an ECG within 20 minutes;
admission bloods drawn in the first hour and back 30 to 60 minutes later; troponin drawn early and repeated 1 to 3 hours
later (a high-sensitivity troponin I, in ng/L, upper reference limit 26); imaging when clinically indicated; physician and
nursing notes that follow the results rather than precede them. Vital signs should evolve with the clinical story and
treatment. Notes must agree with the structured data above them and may quote its values.

Hard rules:
- Use the exact vocabulary in the schema for comorbidities, admission reason, ECG fields, lab names and imaging modality.
  Comorbidities means only conditions from that list; other history (hypertension, smoking, cholesterol, family history,
  obesity, alcohol) belongs in the triage note and in risk_factors.
- triage_note: 4 to 7 sentences from the triage nurse. It starts with the age as "<age>-year-old", states the complaint, onset,
  relevant history and habits, and medications. risk_factors quotes are copied EXACTLY from this note.
- risk_factors: one entry per key listed (not age_over_65). present=true needs a verbatim quote; present=false may quote an
  explicit denial in the note, or have null quote and value if the note is silent.
- complaint_text: the patient's presenting complaint in a clinician's words, one or two sentences, with onset and character.
- All numbers are plain numbers (no units in the value). Do not invent new field names."""


def author(b: Brief, *, attempts: int = 5) -> AuthoredPatient:
    client = cohere.ClientV2()
    user = (f"Write this patient.\n\nBrief: {b.story}\n\nRequired: age {b.age}, sex {b.sex}, hospital_num {b.hospital}. "
            f"Give the patient a fictional full name that fits their background.\nAfter the triage note write 4 to 6 follow-up "
            f"notes (physician reviews, results, tracings, plan) at their own times. Use note types: visit, lab, diagnostic.")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    last: list[str] = []
    for attempt in range(attempts):
        text = ""
        for retry in range(4):
            try:
                response = client.chat(model=config.CHAT_MODEL, messages=messages, temperature=0.7, seed=zlib.crc32(b.slug.encode()) % 100_000,
                                       response_format={"type": "json_object", "json_schema": AuthoredPatient.model_json_schema()})
                text = "".join(getattr(c, "text", "") for c in response.message.content if c.type == "text")
                break
            except TooManyRequestsError:
                time.sleep(2 ** (retry + 1))
        try:
            patient = AuthoredPatient.model_validate_json(text)
            patient.vitals.sort(key=lambda v: v.hours)
            patient.notes.sort(key=lambda n: n.hours)
            last = problems(patient, b)
        except ValueError as err:
            patient, last = None, [f"the JSON did not match the schema: {str(err)[:300]}"]
        if not last:
            return patient
        print(f"  {b.slug}: attempt {attempt + 1} rejected ({len(last)} problems)", flush=True)
        messages += [{"role": "assistant", "content": text or "{}"},
                     {"role": "user", "content": "That record has problems. Return the COMPLETE corrected JSON again, fixing every "
                      "one of these and changing nothing else:\n- " + "\n- ".join(last[:12])}]
    raise SystemExit(f"{b.slug}: still invalid after {attempts} attempts:\n- " + "\n- ".join(last))


def load_or_author(b: Brief, regenerate: bool) -> AuthoredPatient:
    path = CACHE / f"{b.slug}.json"
    if path.exists() and not regenerate:
        cached = AuthoredPatient.model_validate_json(path.read_text())
        if not problems(cached, b):
            return cached
        print(f"  {b.slug}: cached record no longer passes validation; authoring again", flush=True)
    patient = author(b)
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(patient.model_dump_json(indent=2))
    return patient


# ------------------------------------------------------------------------------------------------------- build
def stamp(start: datetime, hours: float) -> str:
    return (start + timedelta(seconds=round(hours * 3600))).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_raw(a: AuthoredPatient, start: datetime, number: int) -> RawRecord:
    raw = RawRecord(presentation_time=stamp(start, 0), income_quintile=None, comorbidities=list(a.comorbidities),
                    admission_reasons=[a.admission_reason])
    for v in a.vitals:
        for kind in ("hr", "sbp", "dbp", "respiratory_rate", "temperature"):
            raw.vitals.append((stamp(start, v.hours), kind, round(getattr(v, kind), 1), VITAL_UNITS[kind]))
    for e in a.ecgs:
        raw.ecgs.append((stamp(start, e.hours), {c: getattr(e, c) for c in ECG_VALUES}))
    for n, lab in enumerate(sorted(a.labs, key=lambda l: (l.collected_hours, l.test_name)), start=1):
        raw.labs.append((f"P{number}-lab-{n}", lab.test_name, round(lab.value, 1), LAB_UNITS[lab.test_name],
                         stamp(start, lab.collected_hours), stamp(start, lab.resulted_hours)))
    for n, order in enumerate(sorted(a.imaging, key=lambda i: i.hours), start=1):
        raw.imaging.append((f"P{number}-img-{n}", order.modality, stamp(start, order.hours)))
    raw.validate()
    return raw


def to_case(a: AuthoredPatient, start: datetime, number: int) -> PatientCase:
    factors = {f.key: f for f in default_risk_factors(start)}
    for s in a.risk_factors:
        factors[s.key] = factors[s.key].model_copy(update={
            "present": s.present, "value": s.value if s.present else None, "quote": s.quote, "updated_at": start})
    age_quote = re.search(rf"\b{a.age}[- ]year[- ]old\b", a.triage_note).group(0)
    factors["age_over_65"] = factors["age_over_65"].model_copy(update={
        "present": a.age > 65, "value": f"{a.age} years", "quote": age_quote, "updated_at": start})
    entries = [Entry(entry_id=uuid.uuid5(NAMESPACE, f"{SOURCE}:{number}:intake").hex, type=EntryType.intake,
                     title="Triage note", content=a.triage_note, language="en", created_at=start)]
    for k, note in enumerate(a.notes, start=1):
        entries.append(Entry(entry_id=uuid.uuid5(NAMESPACE, f"{SOURCE}:{number}:note{k}").hex, type=EntryType(note.type),
                             title=note.title, content=note.content, language="en",
                             created_at=start + timedelta(seconds=round(note.hours * 3600))))
    case = PatientCase(case_id=uuid.uuid5(NAMESPACE, f"{SOURCE}:{number}").hex,
                       profile=PatientProfile(name=a.name, age=a.age, sex=a.sex),
                       risk_factors=[factors[k] for k in RISK_FACTOR_LABELS], entries=entries)
    return case.model_copy(update={"risk": ml_tool.assess(case).model_copy(update={"assessed_at": start})})


def summarize(b: Brief, a: AuthoredPatient) -> str:
    trop = sorted((l for l in a.labs if l.test_name == TROPONIN), key=lambda l: l.collected_hours)
    events = [(0, "triage vitals")] + [(e.hours, "ECG") for e in a.ecgs] + [(l.collected_hours, "trop drawn") for l in trop] + \
             [(l.resulted_hours, f"trop {l.value:g}") for l in trop] + [(o.hours, o.modality) for o in a.imaging] + \
             [(n.hours, f"{n.type} note") for n in a.notes]
    line = ", ".join(f"{h:g}h {what}" for h, what in sorted(events))
    return f"{'MI ' if b.mi else '   '} {a.name} ({a.age}{a.sex[0].upper()}) {a.admission_reason}: {line}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--labels-dir", type=Path, default=DEFAULT_LABELS)
    parser.add_argument("--regenerate", action="store_true", help="ask Cohere again even for cached patients")
    parser.add_argument("--rebuild", action="store_true", help="delete the demo database first")
    args = parser.parse_args()
    if not config.CO_API_KEY:
        raise SystemExit("CO_API_KEY is not set (backend/.env)")

    with ThreadPoolExecutor(max_workers=5) as pool:
        authored = list(pool.map(lambda b: load_or_author(b, args.regenerate), BRIEFS))
    if len({a.name for a in authored}) != len(authored):
        raise SystemExit("two patients were given the same name; rerun with --regenerate")

    if args.rebuild:
        for suffix in ("", "-wal", "-shm"):
            Path(f"{args.db}{suffix}").unlink(missing_ok=True)
    store = CaseStore(str(args.db))
    print(f"database {args.db} at schema v{store.init()}")
    now = utcnow()
    with store.bulk_write() as conn:
        existing = store.imported_refs(conn, SOURCE)
        for number, (b, a) in enumerate(zip(BRIEFS, authored), start=1):
            if str(number) in existing:
                continue
            start = datetime.strptime(b.arrival, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            store.insert_imported(conn, to_case(a, start, number), created_at=now, source=SOURCE, source_ref=str(number),
                                  hospital_num=a.hospital_num, admission_reason=a.admission_reason,
                                  presenting_complaint=a.complaint_text, raw=to_raw(a, start, number))
    args.labels_dir.mkdir(parents=True, exist_ok=True)
    with (args.labels_dir / "labels_train.csv").open("w", newline="") as stream:  # the evaluation reader's file name
        writer = csv.writer(stream)
        writer.writerow(["genc_id", "mi_6h"])
        writer.writerows((n, int(b.mi)) for n, b in enumerate(BRIEFS, start=1))
    print(f"labels (outside the database): {args.labels_dir}\n")
    print("\n".join(f"{n:>2}. {summarize(b, a)}" for n, (b, a) in enumerate(zip(BRIEFS, authored), start=1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
