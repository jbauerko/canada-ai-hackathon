"""Author up to 100 fictional demo patients with Cohere and load them into a demo database.

Each patient starts from a fixed fictional brief. Cohere can author a full chart, or write intakes and initial
observations in smaller batches. The batched path adds reproducible time-stamped events consistent with each brief.
Both paths load the same raw encounter, complaint, history, vitals, ECG, lab, and imaging tables used by gemSim.

Timestamps are validated, not trusted. A record is rejected and sent back to the model with the exact problems until it
passes: first vitals at arrival, first ECG within 20 minutes, troponin first drawn within the hour and repeated at
least an hour apart, every result back after a realistic turnaround and inside the 6-hour window, notes in order and
never before the result or tracing they describe, and values inside physiological limits. The troponin pattern has to
match the brief (rising, flat-high, normal, or not ordered). Risk factor quotes must be verbatim from the triage note.

Authored records are cached in backend/data/demo_patients/ so re-running costs nothing; --regenerate asks Cohere again.
Synthetic MI labels are written alongside the cohort, outside the patient database.

For staged publication, generate into a separate DB, run score_patients.py on it for both models at all 25 quarter-hour
cutoffs, then rerun this script against the demo database with --scored-db pointing to the staged database.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import uuid
import zlib
from itertools import batched
from collections import defaultdict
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
from pydantic import BaseModel, Field  # noqa: E402

from cohere_kit.chat import complete  # noqa: E402
from cohere.core import ApiError  # noqa: E402
import httpx  # noqa: E402
from cohere.errors import TooManyRequestsError  # noqa: E402

SOURCE = "demo_cohere"
CACHE = BACKEND / "data" / "demo_patients"
DEFAULT_DB = BACKEND / "data" / "demo.sqlite3"
DEFAULT_LABELS = BACKEND / "model" / "output" / "demo_labels"
WINDOW = 6.0
TROPONIN = "High-sensitivity troponin I"
URL_99 = 26.0  # the assay's 99th-percentile upper reference limit, ng/L
SCORE_GRID = {step / 4 for step in range(25)}
DEMO_MODELS = {"embedding", "embedding-narrow"}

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


class IntakeDraft(BaseModel):
    id: str
    complaint: str = Field(min_length=24, max_length=340)
    context: str = Field(min_length=16, max_length=260)
    reason: Reason
    pulse: int = Field(ge=42, le=180)
    systolic: int = Field(ge=75, le=210)
    diastolic: int = Field(ge=38, le=125)
    breaths: int = Field(ge=10, le=36)
    temperature: float = Field(ge=35.5, le=40.5)
    creatinine: float = Field(ge=38, le=500)
    white_count: float = Field(ge=2, le=30)
    haemoglobin: float = Field(ge=65, le=190)
    imaging: Modality | None


class IntakeBatch(BaseModel):
    patients: list[IntakeDraft]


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
    name: str | None = None
    first_trop_below_limit: bool = False


BRIEFS = (
    Brief("stemi-inferior", True, 58, "male", 1, "2026-12-08T07:42:00Z",
          "Classic inferior STEMI. Two hours of crushing central chest pressure radiating to the jaw and left arm, with "
          "sweating and nausea, started while shovelling snow. Current smoker, treated hypertension, high cholesterol, father "
          "had a heart attack at 54. ECG shows inferior ST elevation. Troponin is already above the limit at the first draw "
          "and climbs steeply. The team activates the cath lab.",
          "rising", "st_segment=Elevation", (), name="Hang Zeng"),
    Brief("nstemi-atypical-diabetic", True, 71, "female", 3, "2026-12-08T13:15:00Z",
          "NSTEMI with an atypical presentation in a woman with type 2 diabetes. Two days of unusual tiredness, breathlessness "
          "on stairs, nausea and an aching jaw, but no real chest pain. ECG shows only lateral ST depression and nonspecific "
          "changes. First troponin is just above the limit and then rises. Hypertensive, former smoker.",
          "rising", None, ("Diabetes",), name="Gurneet Kaur Sangha"),
    Brief("nstemi-early-troponin", True, 64, "male", 5, "2026-12-08T22:30:00Z",
          "NSTEMI where the early data look reassuring. Three days of chest pressure on exertion, now constant for 90 minutes. "
          "The first ECG is normal and the FIRST troponin is below the 26 ng/L limit. A repeat ECG about three hours in shows "
          "anterior T-wave inversion and the repeat troponins rise well above the limit. Overweight, hyperlipidemia.",
          "rising", "t_wave=Inverted", (), name="Ethan Yiu"),
    Brief("costochondritis", False, 52, "female", 2, "2026-12-09T09:05:00Z",
          "Chest wall pain. Sharp left-sided chest pain for a day after a bad cough and moving boxes, worse on deep breathing "
          "and pressing on the ribs, no sweating or breathlessness. Normal ECG, normal troponin on two draws, reassured and "
          "discharged with analgesia.",
          "normal", None, (), name="Ethan Currie"),
    Brief("reflux-chest-pain", False, 47, "male", 4, "2026-12-09T19:40:00Z",
          "Reflux mimicking cardiac pain. Burning retrosternal pain after a large spicy dinner, relieved by antacids, worse "
          "lying flat, no exertional pattern. Overweight, drinks alcohol most days. Normal ECG, normal troponin, improves with "
          "an antacid and a proton-pump inhibitor.",
          "normal", None, (), name="Arthur Currie"),
    Brief("ckd-chronic-troponin", False, 78, "male", 1, "2026-12-09T03:20:00Z",
          "Breathlessness with a chronically raised troponin and no MI. Worsening shortness of breath for a week in a man with "
          "chronic kidney disease, heart failure and diabetes. ECG shows LBBB (known, old). Troponin is persistently above the "
          "limit but FLAT across draws (changes under 15 percent), creatinine is high. Treated as decompensated heart failure "
          "with chronic myocardial injury.",
          "flat_high", None, ("Chronic kidney disease", "Congestive heart failure", "Diabetes"), name="Mark Carney"),
    Brief("heart-failure", False, 73, "female", 3, "2026-12-09T15:55:00Z",
          "Decompensated heart failure. Progressive leg swelling, orthopnoea and breathlessness over ten days after running out "
          "of her diuretic. ECG shows atrial fibrillation with a controlled rate. Troponin normal. Chest X-ray with pulmonary "
          "congestion and a bedside echo. Improves with IV diuretic.",
          "normal", None, ("Congestive heart failure",), name="Narendra Modi"),
    Brief("pneumonia", False, 45, "male", 2, "2026-12-10T06:10:00Z",
          "Community-acquired pneumonia. Three days of productive cough, fever and pleuritic right-sided chest pain. Febrile, "
          "tachycardic, raised white count. Chest X-ray with right lower lobe consolidation. No troponin was sent because "
          "the picture was clearly respiratory.",
          "none", None, (), True, name="Troy Vasiga"),
    Brief("urinary-delirium", False, 81, "female", 5, "2026-12-10T11:25:00Z",
          "Delirium from a urinary tract infection in a woman with dementia, sent from a nursing home with new confusion, "
          "poor intake and a low-grade fever. No chest pain or breathlessness. Mildly raised creatinine and white count. No "
          "troponin was sent.",
          "none", None, ("Dementia",), True, name="David Jao"),
    Brief("afib-rvr", False, 39, "female", 4, "2026-12-10T17:50:00Z",
          "New atrial fibrillation with a fast ventricular rate. Sudden palpitations and lightheadedness for three hours after "
          "heavy caffeine and little sleep, no chest pain. ECG shows atrial fibrillation. Heart rate near 150 on arrival "
          "settles after rate control over the next hours. Troponin normal.",
          "normal", "rhythm=Atrial fibrillation", (), name="Justin Trudeau"),
)
assert sum(b.mi for b in BRIEFS) == 3 and len(BRIEFS) == 10

EXTENDED_NAMES = tuple("""
Jocelyn Lam
Aaron Zhang
Raiden Cheng
Cruor Rao
Jess Zhang
Wendy Cheng
Felix Qu
Helena Zhang
Rahib Arham
Kate Yau
Matthew Yang
Faye Zhang
Arcadia Leung
Kathleen Bu
Dhruv Aggarwal
Oscar Zhang
Grace Song
Natasha Prelevic
Shannon Gao
Raya Mardani
Sophia Shin
Emmett Yu
Kaelyn Shen
Elliot Zhou
Alexander Ovesia
Andre Chan
Anna Lian
Ariel Ow
Ava Rabbani-Sockett
Bessie Liu
Darian Shahan
Dasnoor Sidhu
Dixie Patel
Eric Yang
Evan Yang
Hanze Lou
Henry Bright
Jacob Canlas
Julia Wu
Julian de Angelis
Kate Le
Max Lui
Mia Qu
Michael Bottros
Nikko Szablowski
Ravinder Mittal
Ryan Brar
Ryan Rawal
Sinan Hayat
Tavleen Ratra
Zachary Baricaua
Arnav Anil Kotian
Giulia Gucciardi
Gur Niwaz Singh
Jaydon Zhang
Kelly Shen
Lucas Huang
Quazi Jurriyat Ahmed
Rafay Aleem
Ryo S Kumar
Agastya Arora
Amrita Rajaram
Ananya Kapoor
Annie Ma
Briana Han
Cinya Lin
Dharmi Kambodi
Emily Turner
Federico Rizo-Cubillos
Flora Gu
Gopika Vaspate
Hunter Qin
James Zhou
Jasmeet Singh
Jesvina Jesselton
Jin Rong Cheng
Mikayla Preziuso
Nathan Wang
Noriel Lensig
Rose Keenan
Rubina Khan
Ryan Yu
Sanjana Unnikrishnan
Stanley Zhou
Stefanie Shi
Tanya Walia
Michael Giuliani
Jason Zhao
Colin Niu
Alex Song
""".strip().splitlines())


def expanded_briefs() -> tuple[Brief, ...]:
    """Fixed scenario mix, shuffled arrivals, and distinct identities with reproducible authoring prompts."""
    scenarios = (
        ("st-elevation", True, "rising", "st_segment=Elevation", (), False,
         "Acute coronary MI with early regional ST elevation. Vary symptom onset, leads, and the timing of myocardial injury labs."),
        ("late-evidence", True, "rising", "t_wave=Inverted", (), True,
         "MI with normal first ECG and low first troponin. New T inversion appears on a later ECG. The second result provides the first clear evidence."),
        ("atypical", True, "rising", None, ("Diabetes",), True,
         "Atypical MI without chest pressure. Use the assigned setting for onset and lead with breathlessness, nausea, new fatigue, jaw discomfort or presyncope. ECG can stay nondiagnostic."),
        ("chronic-injury", False, "flat_high", None, ("Chronic kidney disease",), False,
         "Chronic myocardial injury with elevated but stable troponin and a plausible competing cause of symptoms. Consider baseline ECG abnormalities without a new ischemic change."),
        ("fast-rhythm", False, "normal", "rhythm=Atrial fibrillation", (), False,
         "Atrial fibrillation with palpitations and a fast initial rate, followed by stabilization. No MI. Troponin stays low."),
        ("exertional-mimic", False, "normal", None, (), False,
         "Exertional chest discomfort that initially resembles ischemia but ultimately has no acute MI. Vary reproducibility, radiation and early uncertainty. Serial results remain low."),
        ("respiratory", False, "none", None, (), False,
         "Respiratory illness with fever or dyspnea and a competing infectious explanation. No suspicion sufficient for troponin testing. Vary ECG and imaging use."),
        ("volume-overload", False, "flat_high", None, ("Congestive heart failure",), False,
         "Fluid overload and stable elevated troponin without MI. Vary whether old ECG abnormalities, edema, or oxygen needs dominate the presentation."),
        ("copd", False, "normal", None, ("Chronic pulmonary disease, including COPD",), False,
         "Pulmonary exacerbation with dyspnea and an initially concerning presentation. Serial troponin stays low. ECG can be normal or show a nonischemic pattern."),
        ("noncardiac-chest", False, "normal", None, (), False,
         "Noncardiac chest or upper abdominal symptom. Choose a reflux, chest wall, or benign gastrointestinal explanation and give a plausible early diagnostic workup."),
        ("presyncope", False, "normal", None, (), False,
         "Near syncope or weakness due to dehydration or a medication effect. Use observed changes in blood pressure or heart rate to distinguish it from MI."),
        ("delirium", False, "none", None, (), False,
         "Delirium or weakness from a noncardiac problem, with a collateral history. No troponin ordered. Vary white count, glucose or electrolytes."),
        ("injury", False, "none", None, (), False,
         "Low-acuity trauma, musculoskeletal complaint or a fall with a clear mechanical explanation. No troponin ordered. Imaging may be appropriate for the injury."),
        ("infection", False, "none", None, (), False,
         "Noncardiac infection presenting with nonspecific symptoms, with no troponin ordered. Vary fever, admission complaint, and actions over time."),
        ("late-non-mi", False, "flat_high", None, (), False,
         "Nonischemic myocardial injury with stable troponin elevation, a plausible competing condition and no acute MI. Space availability of serial results across the visit."),
    )
    settings = ("after routine home activity", "at the end of a work or volunteer shift", "on waking in the morning",
                "while out on an errand", "noticed by family during a visit", "after an evening meal or on the way home")
    workups = ("Favor early bloodwork and a late confirming reassessment.", "Where justified, include repeated vitals and a repeat ECG.",
               "Use a slower lab turnaround and document uncertainty before results return.",
               "Keep imaging sparse unless it matters to the competing diagnosis.",
               "Vary the routine lab abnormalities and use a short reassessment when symptoms change.",
               "Choose test times that differ from round hours and keep initial risk cues ambiguous.")
    planned = [(pattern, scene) for pattern in range(len(scenarios)) for scene in range(len(settings))]
    rng = random.Random(20261211)
    rng.shuffle(planned)
    arrival = datetime(2026, 12, 10, 18, 2, tzinfo=timezone.utc)
    expanded = []
    for i, (pattern, scene) in enumerate(planned):
        slug, mi, trop, ecg, conditions, low_first, story = scenarios[pattern]
        sex = i % 2
        age = rng.randrange(58, 91) if slug in {"delirium", "volume-overload", "chronic-injury"} else rng.randrange(34, 86)
        name = EXTENDED_NAMES[i]
        detail = f"Symptoms first noticed {settings[scene]}. {workups[(pattern + scene) % len(workups)]}"
        expanded.append(Brief(f"extended-{slug}-{scene + 1}", mi, age, ("female", "male")[sex], i % 5 + 1,
                              stamp(arrival, 0), f"{story} {detail}", trop, ecg, conditions, trop == "none", name,
                              low_first))
        arrival += timedelta(minutes=rng.randrange(8, 32) + (90 if i in {29, 59} else 0))
    return BRIEFS + tuple(expanded)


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
    if b.name and a.name != b.name:
        bad.append(f"name must be exactly {b.name!r}")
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
            if (b.slug == "nstemi-early-troponin" or b.first_trop_below_limit) and not values[0] < URL_99:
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
No real person is involved. Return ONLY one JSON object (no markdown fences, no commentary) that validates against the
JSON Schema you are given.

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
- Risk factor quotes: copy character for character from the triage note. If the note does not contain a denial, do not
  invent one: set present=false with quote null and value null. Give the nine keys exactly once each.
- Timing checklist: 3 or more vital sign sets (the first at hours 0, then at least 0.25 h apart); first ECG at 0.1 to 0.3 h;
  first blood draw within 1 h with the full admission panel (creatinine, urea, glucose, potassium, sodium, wbc, haemoglobin);
  a result comes back 0.5 to 1.0 h after collection (troponin 0.5 to 1.0 h); troponin draws at least 1 h apart; every
  result back by hour 6; follow-up notes start at 0.25 h or later and never precede the result, ECG or image they discuss.
- All numbers are plain numbers (no units in the value). Do not invent new field names."""


def author(b: Brief, *, attempts: int = 5, model: str | None = None) -> AuthoredPatient:
    if not config.CO_API_KEY:
        raise SystemExit("CO_API_KEY is not set (backend/.env)")
    schema = json.dumps(AuthoredPatient.model_json_schema())
    name = f"Use exactly this fictional name: {b.name}." if b.name else "Give the patient a fictional full name."
    testing = {"rising": "At least three strictly rising troponins; last ≥52 ng/L and ≥1.5 times the first.",
               "flat_high": "At least two troponins, all >26 ng/L, highest no more than 1.15 times the lowest.",
               "normal": "At least two troponins, all ≤20 ng/L.", "none": "Do not include any troponin."}[b.trop]
    if b.first_trop_below_limit:
        testing += " First troponin strictly below 26 ng/L."
    ecg = "An ECG is optional." if b.ecg_optional else "Include an ECG within 20 minutes."
    if b.ecg:
        ecg += f" At least one tracing must have {b.ecg}."
    user = (f"Write this patient.\n\nBrief: {b.story}\n\nRequired: age {b.age}, sex {b.sex}, hospital_num {b.hospital}. "
            f"{name}\n{testing} {ecg}\nKeep the presenting complaint and triage note limited to observed facts at arrival. "
            f"The eventual diagnosis and results that arrive later must stay out of both fields. After triage write 3 to 4 follow-up "
            f"notes (physician reviews, results, tracings, plan) at their own times. Use note types: visit, lab, diagnostic.\n\n"
            f"JSON Schema:\n{schema}")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    last: list[str] = []
    for attempt in range(attempts):
        text = ""
        try:
            text = complete(messages, model=model or config.CHAT_MODEL, operation="synthetic patient authoring",
                            timeout=240, retry_timeout=True, temperature=0.7, seed=zlib.crc32(b.slug.encode()) % 100_000)
            patient = AuthoredPatient.model_validate_json(text[text.find("{"): text.rfind("}") + 1])
            patient.vitals.sort(key=lambda v: v.hours)
            patient.notes.sort(key=lambda n: n.hours)
            last = problems(patient, b)
        except (TooManyRequestsError, httpx.TimeoutException) as err:
            patient, last = None, [type(err).__name__]
        except ApiError as err:
            if (err.status_code or 0) < 500:
                raise
            patient, last = None, [type(err).__name__]
        except ValueError as err:
            patient, last = None, [f"the JSON did not match the schema: {str(err)[:300]}"]
        if not last:
            return patient
        print(f"  {b.slug}: attempt {attempt + 1} rejected: {'; '.join(last[:4])}", flush=True)
        messages += [{"role": "assistant", "content": text or "{}"},
                     {"role": "user", "content": "That record has problems. Return the COMPLETE corrected JSON again, fixing every "
                      "one of these and changing nothing else:\n- " + "\n- ".join(last[:12])}]
    raise SystemExit(f"{b.slug}: still invalid after {attempts} attempts:\n- " + "\n- ".join(last))


def load_or_author(b: Brief, regenerate: bool, model: str | None = None) -> AuthoredPatient:
    path = CACHE / f"{b.slug}.json"
    if path.exists() and not regenerate:
        cached = AuthoredPatient.model_validate_json(path.read_text())
        if not problems(cached, b):
            return cached
        print(f"  {b.slug}: cached record no longer passes validation; authoring again", flush=True)
    patient = author(b, model=model)
    CACHE.mkdir(parents=True, exist_ok=True)
    temporary = CACHE / f".{b.slug}-{uuid.uuid4().hex}.tmp"
    temporary.write_text(patient.model_dump_json(indent=2))
    temporary.replace(path)
    return patient


def expand_intake(b: Brief, draft: IntakeDraft) -> AuthoredPatient:
    """Give a Cohere-authored intake an event clock and model-compatible, brief-constrained observations."""
    rng = random.Random(zlib.crc32(b.slug.encode()))
    triage = f"{b.age}-year-old patient. {draft.complaint} {draft.context}"
    if b.require:
        triage += f" Documented history: {', '.join(b.require)}."
    condition_keys = {"diabetes": "Diabetes", "ckd": "Chronic kidney disease"}
    factors = []
    for key in RISK_FACTOR_KEYS:
        if key != "age_over_65":
            quote = condition_keys.get(key) if condition_keys.get(key) in b.require else None
            factors.append(FactorStatement(key=key, present=quote is not None, value=quote, quote=quote))

    vital_times = [0, rng.uniform(.55, 1.3), rng.uniform(1.85, 2.9), rng.uniform(3.5, 4.8)]
    if rng.randrange(3) == 0:
        vital_times.pop(2)
    pressures = min(draft.diastolic, draft.systolic - 18)
    vitals = [VitalSet(hours=h, hr=draft.pulse + (min(0, 92 - draft.pulse) if index > 1 else 0) + (rng.randint(-5, 4) if index else 0),
                       sbp=draft.systolic + (rng.randint(-6, 10) if index else 0),
                       dbp=pressures + (rng.randint(-3, 5) if index else 0), respiratory_rate=draft.breaths,
                       temperature=round(draft.temperature - min(index * .15, max(0, draft.temperature - 36.5)), 1))
              for index, h in enumerate(vital_times)]

    findings = dict(rhythm="Normal sinus", st_segment="Normal", t_wave="Normal", q_wave="Normal",
                    affected_region="None", conduction_abnormality="None")
    ecgs = []
    if not b.ecg_optional or rng.randrange(3) == 0:
        late_ecg = b.ecg == "t_wave=Inverted" or (b.mi and b.first_trop_below_limit and rng.randrange(2) == 0)
        if b.ecg and not late_ecg:
            key, value = b.ecg.split("=")
            findings[key] = value
            if key == "st_segment":
                findings["affected_region"] = rng.choice(("Inferior", "Anterior", "Lateral"))
        ecgs.append(EcgRead(hours=rng.uniform(.08, .30), **findings))
        if late_ecg or rng.randrange(2) == 0:
            if late_ecg:
                findings.update(t_wave="Inverted", affected_region=rng.choice(("Anterior", "Lateral")))
            if findings["rhythm"] == "Atrial fibrillation" and rng.randrange(3) == 0:
                findings["rhythm"] = "Normal sinus"
            ecgs.append(EcgRead(hours=rng.uniform(2.0, 3.6), **findings))

    drawn = rng.uniform(.22, .88)
    initial = dict(creatinine=draft.creatinine, urea=rng.uniform(3, 11), glucose=rng.uniform(4, 15),
                   potassium=rng.uniform(3.5, 5.6), sodium=rng.uniform(129, 145),
                   wbc=draft.white_count, haemoglobin=draft.haemoglobin)
    labs = [LabResult(test_name=name, value=round(value, 1), collected_hours=drawn,
                      resulted_hours=drawn + rng.uniform(.3, .9)) for name, value in initial.items()]
    if b.trop != "none":
        first = rng.uniform(3, 24) if b.first_trop_below_limit else rng.uniform(31, 160)
        if b.trop == "rising":
            values = [first, max(35, first * rng.uniform(1.6, 3.1)), max(68, first * rng.uniform(3.3, 7))]
        elif b.trop == "flat_high":
            values = [first, round(first * rng.uniform(.98, 1.08), 1)]
        else:
            values = [rng.uniform(1, 16), rng.uniform(1, 19)]
        for collected, value in zip([drawn, drawn + rng.uniform(1.25, 2.55), rng.uniform(4.58, 4.9)], values):
            labs.append(LabResult(test_name=TROPONIN, value=round(value, 1), collected_hours=collected,
                                  resulted_hours=collected + rng.uniform(.49, .94)))

    imaging = [ImagingOrder(modality=draft.imaging, hours=rng.uniform(.36, 2.4))] if draft.imaging else []
    notes = [ClinicalNote(hours=.25, type="visit", title="Initial reassessment", content=draft.context)]
    if ecgs:
        notes.append(ClinicalNote(hours=ecgs[0].hours + .12, type="diagnostic", title="Initial ECG",
                                  content=f"Rhythm: {ecgs[0].rhythm}. ST segment: {ecgs[0].st_segment}. T wave: {ecgs[0].t_wave}."))
    for lab in labs:
        if lab.test_name == TROPONIN or (b.trop == "none" and lab.test_name in {"creatinine", "wbc"}):
            notes.append(ClinicalNote(hours=min(WINDOW, lab.resulted_hours + .09), type="lab",
                                      title=f"{lab.test_name.capitalize()} result", content=f"Result: {lab.value:g} {LAB_UNITS[lab.test_name]}."))
    return AuthoredPatient(name=b.name, age=b.age, sex=b.sex, hospital_num=b.hospital, complaint_text=draft.complaint,
                           admission_reason=draft.reason, comorbidities=list(b.require), triage_note=triage,
                           risk_factors=factors, vitals=vitals, ecgs=ecgs, labs=labs, imaging=imaging,
                           notes=sorted(notes, key=lambda note: note.hours))


def author_intake_batch(briefs: list[Brief], model: str, attempts: int = 4) -> None:
    if not config.CO_API_KEY:
        raise SystemExit("CO_API_KEY is not set (backend/.env)")
    schema = IntakeBatch.model_json_schema()
    for attempt in range(attempts):
        pending = [b for b in briefs if not (CACHE / f"{b.slug}.json").exists()]
        if not pending:
            return
        cases = "\n".join(f"{b.slug} | {b.age} years | {b.sex} | {b.story}" for b in pending)
        instructions = ("Return only JSON with one intake for every given fictional case id. Use the eventual scenario only "
                        "to plan the intake. Complaint and context must describe distinct observations and history already "
                        "known at triage, without later test findings or the final diagnosis. Do not include the patient's "
                        "age in complaint or context. Pick plausible first vital signs and routine labs, and null for no imaging. "
                        "Match the schema vocabulary exactly. The id must exactly match the supplied case id.")
        messages = [{"role": "user", "content": f"{instructions}\n{cases}\nSchema: {json.dumps(schema)}"}]
        try:
            text = complete(messages, model=model, operation="synthetic intake batch", timeout=60, temperature=.65)
            drafts = json.loads(text[text.find("{"): text.rfind("}") + 1]).get("patients", [])
        except (ApiError, httpx.RequestError, ValueError) as err:
            if isinstance(err, ApiError) and err.status_code not in {429, 500, 502, 503, 504}:
                raise
            print(f"  Intake batch attempt {attempt + 1}: {type(err).__name__}", flush=True)
            continue
        drafts_by_id = {draft.get("id"): draft for draft in drafts if isinstance(draft, dict)}
        for b in pending:
            if b.slug not in drafts_by_id:
                continue
            try:
                draft = IntakeDraft.model_validate(drafts_by_id[b.slug])
            except ValueError as err:
                print(f"  {b.slug}: invalid intake fields: {str(err)[:180]}", flush=True)
                continue
            patient = expand_intake(b, draft)
            problems_found = problems(patient, b)
            if problems_found:
                print(f"  {b.slug}: {'; '.join(problems_found)}", flush=True)
                continue
            path = CACHE / f"{b.slug}.json"
            try:
                with path.open("x") as handle:
                    handle.write(patient.model_dump_json(indent=2))
            except FileExistsError:
                continue
        print(f"  Intake batch attempt {attempt + 1}: {len(drafts)} drafts received", flush=True)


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


def validated_scores(path: Path, count: int) -> dict[int, list[tuple]]:
    if not path.is_file():
        raise SystemExit(f"Missing scored staging database: {path}")
    scores = defaultdict(list)
    grids = defaultdict(set)
    with CaseStore(str(path))._conn() as conn:
        rows = conn.execute(
            """SELECT p.source_ref, m.* FROM model_predictions m JOIN patients p ON p.id=m.patient_id
               WHERE p.source=?""", (SOURCE,),
        )
        for row in rows:
            n, model, hours = int(row["source_ref"]), row["model"], row["cutoff_hours"]
            if model not in DEMO_MODELS | {"base-unmasked"} or not 1 <= n <= count:
                continue
            if row["patient_id"] != uuid.uuid5(NAMESPACE, f"{SOURCE}:{n}").hex:
                raise SystemExit(f"Mismatched staging patient ID for demo chart {n}")
            grids[n, model].add(hours)
            scores[n].append((row["patient_id"], model, hours, row["probability"], row["baseline"],
                              json.loads(row["group_drivers"]), json.loads(row["top_features"]),
                              row["artifact_sha256"], datetime.fromisoformat(row["computed_at"])))
    if any(grids[n, model] != SCORE_GRID for n in range(1, count + 1) for model in DEMO_MODELS):
        raise SystemExit("The staging database must have all 25 cutoffs for both models for every demo patient")
    return scores


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--labels-dir", type=Path, default=DEFAULT_LABELS)
    parser.add_argument("--regenerate", action="store_true", help="ask Cohere again even for cached patients")
    parser.add_argument("--count", type=int, default=10, choices=range(10, 101), metavar="10..100")
    parser.add_argument("--workers", type=int, default=5, choices=range(1, 13), metavar="1..12")
    parser.add_argument("--chat-model", help="override the Cohere authoring model")
    parser.add_argument("--batch-intake", action="store_true",
                        help="generate intake text and initial observations in Cohere batches, then build validated timed events")
    parser.add_argument("--scored-db", type=Path, help="publish validated staged predictions with each newly inserted patient")
    parser.add_argument("--rebuild", action="store_true", help="delete the demo database first")
    args = parser.parse_args()
    briefs = expanded_briefs()[:args.count]
    scores = validated_scores(args.scored_db, args.count) if args.scored_db else {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        if args.batch_intake:
            CACHE.mkdir(parents=True, exist_ok=True)
            uncached = [b for b in briefs if b.name and not (CACHE / f"{b.slug}.json").exists()]
            list(pool.map(lambda batch: author_intake_batch(list(batch), args.chat_model or config.FAST_CHAT_MODEL),
                          batched(uncached, 5)))
        authored = list(pool.map(lambda b: load_or_author(b, args.regenerate, args.chat_model), briefs))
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
        inserted_scores = []
        for number, (b, a) in enumerate(zip(briefs, authored), start=1):
            if str(number) in existing:
                continue
            start = datetime.strptime(b.arrival, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            store.insert_imported(conn, to_case(a, start, number), created_at=now, source=SOURCE, source_ref=str(number),
                                  hospital_num=a.hospital_num, admission_reason=a.admission_reason,
                                  presenting_complaint=a.complaint_text, raw=to_raw(a, start, number))
            inserted_scores.extend(scores.get(number, ()))
        if inserted_scores:
            store.save_predictions(conn, inserted_scores)
            for patient_id in {row[0] for row in inserted_scores}:
                store.recompute_flags(conn, patient_id=patient_id)
    args.labels_dir.mkdir(parents=True, exist_ok=True)
    label_path = args.labels_dir / "labels_train.csv"
    tmp_path = label_path.with_name(f".{uuid.uuid4().hex}.csv")
    with tmp_path.open("w", newline="") as stream:  # the evaluation reader's file name
        writer = csv.writer(stream)
        writer.writerow(["genc_id", "mi_6h"])
        present = existing | {str(n) for n in range(1, args.count + 1)}
        writer.writerows((n, int(b.mi)) for n, b in enumerate(expanded_briefs(), start=1) if str(n) in present)
    tmp_path.replace(label_path)
    print(f"labels (outside the database): {args.labels_dir}\n")
    print("\n".join(f"{n:>2}. {summarize(b, a)}" for n, (b, a) in enumerate(zip(briefs, authored), start=1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
