#!/usr/bin/env python3
"""
stage1/core/hdn/concepts.py -- FIXED, AUTHORED clinical vocabularies and
deterministic parsers (no fitted vocabulary, no learned text features).

  parse_complaint(text) -> {"sym": {concept: state}, "attrs": {...}}
      states: present | denied | history | uncertain | conflict  (absent
      concepts are simply not in the dict = UNKNOWN, never "no")
  parse_comorbidity(text) -> {"present": {cat}, "absent": {cat},
      "ckd_stage": float|None, "other": bool}
  parse_ecg(row) -> {component: "present"|"absent"} (omitted = unknown)
  Negation / temporality: a left-to-right scope machine. Cues (denies, no,
  without, negative for ... / history of, previous ... / possible, ? ...)
  set the scope for the concepts that follow; "but", "however", "currently",
  "reports", "presenting with" ... reset it. So "history of chest pain,
  currently denies chest pain" -> chest_pain: {history, denied}.

Contract: pure functions, stdlib only, deterministic. Wording this
vocabulary does not know is silently UNKNOWN (that is what the language
stress cohort measures).
HDN-safe.

Self-test:  .venv/bin/python -m stage1.core.hdn.concepts
"""

import re

SYMPTOM_LEX = {
    "chest_pain": r"chest (?:pain|pressure|tightness|heaviness|discomfort|"
                  r"burning)|(?:pain|pressure|tightness|discomfort|"
                  r"burning(?: sensation)?) (?:in|across|over) (?:the |his |"
                  r"her )?chest|tight chest|heavy feeling in the chest|"
                  r"\bcp\b|angina|thoracic (?:pain|discomfort)|"
                  r"precordial (?:pain|discomfort)",
    "dyspnea": r"shortness of breath|\bsob\b|short of breath|breathless\w*|"
               r"difficulty breathing|dyspn\w*|trouble breathing",
    "diaphoresis": r"diaphore\w*|sweating|sweaty|cold sweats?|perspir\w*",
    "nausea": r"nause\w*|queas\w*",
    "vomiting": r"vomit\w*|emesis|threw up|throwing up",
    "fatigue": r"fatigue\w*|tired\w*|exhaust\w*|malaise|run-down",
    "weakness": r"weakness|weak\b|feeble",
    "dizziness": r"dizz\w*|light-?headed\w*",
    "syncope": r"syncop\w*|faint\w*|passed? out|passing out|collapse\w*|"
               r"black(?:ed|ing) out",
    "palpitations": r"palpitations?|racing heart|heart racing|"
                    r"skipped beats|fluttering in the chest",
    "epigastric": r"epigastric (?:pain|discomfort)|upper abdominal pain|"
                  r"pit of the stomach",
    "fever": r"fever\w*|febrile|chills",
    "cough": r"cough\w*",
    "confusion": r"confus\w*|disorient\w*|altered mental status",
}
RADIATION_LEX = {
    "rad_arm": r"(?:left |right )?arm\b", "rad_jaw": r"jaw",
    "rad_shoulder": r"shoulder", "rad_back": r"\bback\b"}
BASIC_SYMPTOMS = ("chest_pain", "dyspnea", "syncope", "dizziness",
                  "epigastric", "nausea", "fatigue", "confusion")
NEG = r"denies|denied|\bno\b|without|negative for|\bnot\b|absent|free of|" \
      r"no evidence of|nil"
HIST = r"history of|hx of|previous\w*|prior|past|had|resolved|earlier "\
       r"episodes? of"
UNC = r"possible|possibly|probable|\?|suspected|unclear|unsure|may have|" \
      r"questionable|uncertain|\bmaybe\b"
AFF = r"presenting with|presents with|reports?|complain\w* of|c/o|" \
      r"complaint of|experiencing|notes?|states?|with"
TERM = r"\bbut\b|however|although|though|except|whereas|currently|now|today"
_CUES = re.compile(
    "|".join(f"(?P<{n}>{p})" for n, p in
             (("term", TERM), ("neg", NEG), ("hist", HIST), ("unc", UNC),
              ("aff", AFF))), re.I)
_SENT = re.compile(r"[.;\n]+")


def _concept_rx():
    return [(c, re.compile(p, re.I)) for c, p in SYMPTOM_LEX.items()]


_CONCEPTS = _concept_rx()


def parse_complaint(text: str) -> dict:
    sym: dict[str, set] = {}
    for sent in _SENT.split(text or ""):
        events = []
        for m in _CUES.finditer(sent):
            events.append((m.start(), "cue", m.lastgroup))
        for c, rx in _CONCEPTS:
            for m in rx.finditer(sent):
                events.append((m.start(), "concept", c))
        scope = "present"
        for _, kind, val in sorted(events, key=lambda e: (e[0], e[1] != "cue")):
            if kind == "cue":
                scope = {"term": "present", "aff": "present", "neg": "denied",
                         "hist": "history", "unc": "uncertain"}[val]
            else:
                sym.setdefault(val, set()).add(scope)
    out = {}
    hx = {c for c, st in sym.items() if "history" in st}
    for c, st in sym.items():
        cur = st - {"history"}
        if "present" in cur and "denied" in cur:
            out[c] = "conflict"
        elif "present" in cur:
            out[c] = "present"
        elif "denied" in cur:
            out[c] = "denied"
        elif "uncertain" in cur:
            out[c] = "uncertain"
        else:
            out[c] = "history"
    low = (text or "")
    for rc, p in RADIATION_LEX.items():
        if re.search(rf"(?:radiat\w*|spread\w*|going|extend\w*)\s+(?:to|into)"
                     rf"\s+(?:the\s+)?(?:{p})", low, re.I):
            out[rc] = "present"
    if re.search(r"(?:no|without|denies)\s+radiation", low, re.I):
        for rc in RADIATION_LEX:
            out.setdefault(rc, "denied")
    return {"sym": out, "hx": hx,
            "attrs": parse_attributes(text or "", out)}


def _hours(num, unit):
    u = unit.lower()
    v = float(num)
    return v / 60 if u.startswith("min") else v * 24 if u.startswith("d") \
        else v


def parse_attributes(text: str, sym: dict) -> dict:
    a = {"onset_h": None, "sudden": None, "exertional": None,
         "persistent": None, "pleuritic": None, "severity": None,
         "quality": None}
    for pat in (r"(\d+(?:\.\d+)?)\s*(minutes?|mins?|hours?|hrs?|h|days?)\s*"
                r"(?:ago|prior|before|earlier)",
                r"(?:for|over the past|past|since)\s*(\d+(?:\.\d+)?)\s*"
                r"(minutes?|mins?|hours?|hrs?|h|days?)\b",
                r"\bx\s?(\d+(?:\.\d+)?)\s*(h|hrs?|hours?|min|mins?|days?|d)\b"):
        m = re.search(pat, text, re.I)
        if m:
            a["onset_h"] = _hours(m.group(1), m.group(2))
            break
    if re.search(r"sudden|abrupt|acute[- ]onset", text, re.I):
        a["sudden"] = 1.0
    elif re.search(r"gradual|insidious|progressive|worsening|increasing", text,
                   re.I):
        a["sudden"] = 0.0
    if re.search(r"exertion|exertional|walking|climbing|stairs|exercis|"
                 r"effort|lifting", text, re.I):
        a["exertional"] = 1.0
    elif re.search(r"at rest|resting|while sitting|woke|awoke|during sleep",
                   text, re.I):
        a["exertional"] = 0.0
    if re.search(r"constant|persistent|ongoing|continuous|unrelenting", text,
                 re.I):
        a["persistent"] = 1.0
    elif re.search(r"intermittent|comes and goes|on and off|episodic", text,
                   re.I):
        a["persistent"] = 0.0
    if re.search(r"pleuritic|worse with (?:deep )?(?:breath|inspiration)|"
                 r"positional|worse (?:when|on) lying|reproducible", text,
                 re.I):
        a["pleuritic"] = 1.0
    m = re.search(r"(\d{1,2})\s*/\s*10", text)
    if m:
        v = int(m.group(1))
        a["severity"] = 3.0 if v >= 7 else 2.0 if v >= 4 else 1.0
    elif re.search(r"severe|crushing|excruciating|worst", text, re.I):
        a["severity"] = 3.0
    elif re.search(r"moderate", text, re.I):
        a["severity"] = 2.0
    elif re.search(r"\bmild|slight|minor", text, re.I):
        a["severity"] = 1.0
    for q, p in (("pressure", r"pressure"), ("tightness", r"tight"),
                 ("heaviness", r"heav"), ("burning", r"burning")):
        if sym.get("chest_pain") == "present" and re.search(p, text, re.I):
            a["quality"] = q
            break
    else:
        if sym.get("chest_pain") == "present":
            a["quality"] = "pain"
    return a


# ----------------------------------------------------------- comorbidity --
COMORB_LEX = {
    "hypertension": r"hypertens\w*|\bhtn\b|high blood pressure",
    "diabetes": r"diabet\w*|\bdm2?\b|\bt[12]dm\b",
    "hyperlipidemia": r"lipid\w*|cholesterol|dyslipid\w*",
    "prior_cad": r"coronary artery disease|\bcad\b|myocardial infarction|"
                 r"prior mi\b|\bmi\b|\bstent\b|\bpci\b|\bcabg\b|bypass|"
                 r"ischemic heart|angina",
    "heart_failure": r"heart failure|\bchf\b|\bhf\b|cardiomyopathy",
    "atrial_fibrillation": r"atrial fibrillation|a-?fib",
    "ckd": r"chronic kidney|\bckd\b|renal insufficiency",
    "pad": r"peripheral arter\w*|\bpad\b|\bpvd\b|peripheral vascular|"
           r"claudication",
    "stroke": r"stroke|\btia\b|\bcva\b|cerebrovascular",
    "copd": r"\bcopd\b|emphysema", "asthma": r"asthma",
    "obesity": r"obes\w*", "osa": r"sleep apnea|\bosa\b",
    "smoker": r"current(?:ly)? smok\w*|\bsmokes\b|active smoker|"
              r"^smoker$|tobacco use",
    "former_smoker": r"former smoker|ex-?smoker|quit smoking",
    "dementia": r"dementia|alzheimer",
}
_CRX = [(c, re.compile(p, re.I)) for c, p in COMORB_LEX.items()]


def parse_comorbidity(text: str) -> dict:
    t = (text or "").strip()
    negated = bool(re.match(r"^(?:no|denies|nil|negative for)\b", t, re.I))
    hit = {c for c, rx in _CRX if rx.search(t)}
    if re.search(r"cardiac history|heart disease", t, re.I) and negated:
        hit |= {"prior_cad", "heart_failure"}
    stage = None
    if "ckd" in hit and not negated:
        m = re.search(r"\bg\s?([1-5])\s?([ab])?\b|stage\s*([1-5])\s?([ab])?",
                      t, re.I)
        if m:
            n = m.group(1) or m.group(3)
            ab = (m.group(2) or m.group(4) or "").lower()
            stage = float(n) + (0.0 if ab in ("", "a") else 0.5)
    return {"present": set() if negated else hit,
            "absent": hit if negated else set(), "ckd_stage": stage,
            "other": not hit}


# ------------------------------------------------------------------ ECG ---
ECG_PAT = [
    ("st_elev", r"st[- ]?(?:segment )?elevation|\bstemi\b|\bste\b"),
    ("st_depr", r"st[- ]?(?:segment )?depression"),
    ("t_inv", r"t[- ]?wave inversion\w*|inverted t[- ]?waves?|t inversion"),
    ("q", r"(?:pathological |pathologic )?q[- ]?waves?"),
    ("nonspecific", r"non-?specific st"),
    ("lbbb", r"lbbb|left bundle"), ("rbbb", r"rbbb|right bundle"),
    ("av_block", r"av block|heart block|atrioventricular"),
    ("afib", r"atrial fibrillation|a-?fib"), ("flutter", r"flutter"),
    ("sinus", r"sinus rhythm|\bnsr\b"), ("sinus_tach", r"sinus tachy\w*"),
]
_EPAT = [(c, re.compile(p, re.I)) for c, p in ECG_PAT]
REGIONS = ("anterior", "inferior", "lateral", "septal", "posterior")
_NEGE = re.compile(r"\bno\b|without|absent|negative for|nil|\bnone\b", re.I)


# Categorical ECG columns hold bare words ("Elevation" in st_segment): the column supplies the context.
ECG_BARE = {
    "rhythm": {"normal sinus": {"sinus": "present", "afib": "absent"},
               "sinus bradycardia": {"sinus": "present", "afib": "absent"},
               "sinus tachycardia": {"sinus_tach": "present", "afib": "absent"},
               "atrial fibrillation": {"afib": "present", "sinus": "absent"}},
    "st_segment": {"elevation": {"st_elev": "present", "st_depr": "absent"},
                   "depression": {"st_depr": "present", "st_elev": "absent"},
                   "normal": {"st_elev": "absent", "st_depr": "absent"}},
    "t_wave": {"inverted": {"t_inv": "present", "nonspecific": "absent"},
               "nonspecific abnormality": {"nonspecific": "present", "t_inv": "absent"},
               "peaked": {"t_inv": "absent", "nonspecific": "absent"},
               "normal": {"t_inv": "absent", "nonspecific": "absent"}},
    "q_wave": {"pathological": {"q": "present"}, "normal": {"q": "absent"}},
}


def parse_ecg(row: dict) -> dict:
    """One ECG row -> {component: present|absent}; unknown = omitted.
    Partial statements stay partial ("No ST elevation; pathological Q
    waves" says nothing about ST depression)."""
    out: dict = {}
    for col in ("rhythm", "st_segment", "t_wave", "q_wave",
                "conductoion_abnormality"):
        txt = row.get(col)
        if not txt:
            continue
        bare = ECG_BARE.get(col, {}).get(txt.strip().lower())
        if bare:
            out.update(bare)
            continue
        for piece in re.split(r"[;,]|\band\b", txt):
            piece = piece.strip()
            if not piece:
                continue
            neg = bool(_NEGE.search(piece))
            matched = False
            for c, rx in _EPAT:
                if rx.search(piece):
                    out[c] = "absent" if neg else "present"
                    matched = True
            if not matched and re.fullmatch(
                    r"normal|none|no acute st changes|no conduction "
                    r"abnormality|normal t waves?", piece, re.I):
                if col == "st_segment":
                    out["st_elev"] = out["st_depr"] = "absent"
                elif col == "t_wave":
                    out["t_inv"] = "absent"
                elif col == "q_wave":
                    out["q"] = "absent"
                elif col == "conductoion_abnormality":
                    for k in ("lbbb", "rbbb", "av_block"):
                        out[k] = "absent"
        if col == "rhythm" and out.get("sinus") == "present":
            out.setdefault("afib", "absent")
    region = (row.get("affected_region") or "").lower()
    if region.strip():
        stems = {"anterior": "anter", "inferior": "infer",
                 "lateral": "later", "septal": "sept",
                 "posterior": "poster"}
        found = [r for r in REGIONS if stems[r] in region]
        for r in REGIONS:
            out[f"region_{r}"] = "present" if r in found else "absent"
    return out
