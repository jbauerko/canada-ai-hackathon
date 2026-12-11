#!/usr/bin/env python3
"""
stage1/core/hdn/features.py -- canonical observations (Obs) and the ONE
deterministic feature builder (in memory; raw CSVs untouched).

  build_obs(raw, num) -> Obs dict   (core fields only + a separate
      `research` dict that the primary builder never touches)
  features(obs, cutoff=None) -> {name: float|None}   the SUPERSET of every
      candidate feature, computed from the Obs; models select columns by
      GROUP. Masking edits the Obs, so every dependent feature (counts,
      composites, deltas) is recomputed, never independently masked.

Rules: unknown = None (never 0); explicit absence = 0.0 only when the text
says so; observations are eligible only if 0 <= t <= cutoff (<= 6 h window);
no identifiers, absolute timestamps, ordering counts, ECG counts, imaging,
admission reasons or income in the primary columns (those live in
`research_features`, which needs allow_research and, for admission reasons,
an explicit provenance flag).
HDN-safe: stdlib only.

Self-test:  .venv/bin/python -m stage1.core.hdn.features
"""

import concepts as C

WINDOW_H = 6.0
PAIR_H = 0.25                       # compatible-measurement interval
BASIC_SYM = C.BASIC_SYMPTOMS
EXP_SYM = ("diaphoresis", "vomiting", "weakness", "palpitations", "fever",
           "cough", "rad_arm", "rad_jaw", "rad_shoulder", "rad_back")
OLD_COND = ("hypertension", "diabetes", "hyperlipidemia", "prior_cad", "ckd",
            "heart_failure", "atrial_fibrillation", "copd", "dementia",
            "smoker")
EXT_COND = ("pad", "stroke", "asthma", "obesity", "osa", "former_smoker")
ALL_COND = OLD_COND + EXT_COND
ECG_BASIC = {"ecg_st_elevation": "st_elev", "ecg_st_depression": "st_depr",
             "ecg_t_inversion": "t_inv", "ecg_nonspecific_st": "nonspecific",
             "ecg_normal_sinus": "sinus", "ecg_lbbb": "lbbb",
             "ecg_afib": "afib"}
ECG_EXP = {"ecg_q_wave": "q", "ecg_rbbb": "rbbb", "ecg_av_block": "av_block",
           "ecg_flutter": "flutter", "ecg_sinus_tach": "sinus_tach",
           **{f"ecg_reg_{r}": f"region_{r}" for r in C.REGIONS}}
ABNORMAL = ("st_elev", "st_depr", "t_inv", "q", "nonspecific", "lbbb",
            "rbbb", "av_block", "afib", "flutter")
ISCH = ("st_elev", "st_depr", "t_inv", "q")
SERIAL_V = (("hr", "heart_rate"), ("sbp", "systolic_bp"),
            ("spo2", "oxygen_saturation"))

GROUPS = {
    "demo": ["age", "sex_male"],
    "sym_basic": [f"sym_{c}" for c in BASIC_SYM],
    "sym_exp": [f"sym_{c}" for c in EXP_SYM] + [
        "hx_chest_pain", "cp_q_pressure", "cp_q_tightness", "cp_q_heaviness",
        "cp_q_burning", "cp_q_pain"],
    "sym_attr": ["att_onset_h", "att_sudden", "att_exertional",
                 "att_persistent", "att_pleuritic", "att_severity"],
    "sym_inter": ["x_exertional_cp", "x_rad_cp", "x_dyspnea_diaph",
                  "x_n_assoc"],
    "comorb_ind": [f"cm_{c}" for c in OLD_COND],
    "comorb_ext": [f"cm_{c}" for c in EXT_COND] + ["cm_ckd_stage",
                                                    "cm_other_count"],
    "comorb_grp": ["g_cardiovascular_n", "g_cardiometabolic_n",
                   "g_atherosclerotic_n", "g_established_cardiac",
                   "g_multi_risk"],
    "ecg_basic": list(ECG_BASIC),
    "ecg_exp": list(ECG_EXP),
    "ecg_comp": ["ecg_ischemic_composite", "ecg_n_abnormal",
                 "ecg_region_abnormal"],
    "vit_raw": ["v_hr", "v_sbp", "v_spo2"],
    "vit_phys": ["v_dbp", "v_rr", "v_temp", "v_shock_index",
                 "v_pulse_pressure", "v_map"],
    "ser_vit": [f"s_{a}_{k}" for a, _ in SERIAL_V
                for k in ("latest", "delta", "interval")],
    "ser_ecg": ["s_ecg_new_abn", "s_ecg_resolved", "s_ecg_latest_ischemic"],
}
NAMES = [n for g in GROUPS.values() for n in g]
INDEX = {n: i for i, n in enumerate(NAMES)}
GROUP_OF = {n: g for g, ns in GROUPS.items() for n in ns}
PROHIBITED_PREFIX = ("research_", "ar_", "ord_", "img_", "inc_", "hosp_")


# ------------------------------------------------------------ canonical ---
def build_obs(raw: dict, num: str) -> dict:
    e = raw["encounters"][num]
    ct = (raw.get("preseting_complaint", {}).get(num) or [{}])[0] \
        .get("complaint_text")
    pc = C.parse_complaint(ct) if ct else {"sym": {}, "hx": set(),
                                            "attrs": {}}
    cond, stage, n_other, rows = {}, None, 0, 0
    for r in raw.get("comorbities", {}).get(num, []):
        rows += 1
        p = C.parse_comorbidity(r.get("comorbities"))
        for c in p["present"]:
            cond[c] = 1.0
        for c in p["absent"]:
            cond.setdefault(c, 0.0)
        if p["ckd_stage"] is not None:
            stage = max(stage or 0.0, p["ckd_stage"])
        n_other += int(p["other"] and not p["absent"])
    ecgs = []
    for r in raw.get("ecg", {}).get(num, []):
        if r.get("t_h") is not None and 0 <= r["t_h"] <= WINDOW_H:
            ecgs.append((r["t_h"], C.parse_ecg(r)))
    ecgs.sort(key=lambda x: x[0])
    vit: dict = {}
    for r in raw.get("vitals", {}).get(num, []):
        if r.get("v") is not None and r.get("t_h") is not None \
                and 0 <= r["t_h"] <= WINDOW_H:
            vit.setdefault(r["vtype"], []).append((r["t_h"], r["v"]))
    for v in vit.values():
        v.sort()
    return {
        "num": num, "age": _f(e.get("age")),
        "male": {"M": 1.0, "F": 0.0}.get(str(e.get("sex") or "")[:1].upper()),
        "has_complaint": ct is not None,
        "sym": pc["sym"], "hx": pc["hx"], "attrs": pc["attrs"],
        "cond": cond, "n_cond_rows": rows, "ckd_stage": stage,
        "n_other": n_other, "ecgs": ecgs, "vit": vit,
        "research": {"hospital": e.get("hospital_num"),
                     "income": e.get("income_quintile"),
                     "reason": (raw.get("admission_reason", {}).get(num)
                                or [{}])[0].get("admission_reason"),
                     "labs": [r.get("test_name") for r in
                              raw.get("labs", {}).get(num, [])],
                     "imaging": [r.get("modality") for r in
                                 raw.get("imaging", {}).get(num, [])],
                     "n_ecg": len(raw.get("ecg", {}).get(num, [])),
                     "t_first_ecg": min([r["t_h"] for r in raw.get("ecg", {})
                                         .get(num, []) if r.get("t_h")
                                         is not None] or [None])
                     if raw.get("ecg", {}).get(num) else None}}


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------- features ---
def _elig(lst, cutoff):
    return [(t, v) for t, v in lst if 0 <= t <= cutoff]


def features(obs: dict, cutoff=None) -> dict:
    cut = WINDOW_H if cutoff is None else min(cutoff, WINDOW_H)
    f = dict.fromkeys(NAMES)
    f["age"], f["sex_male"] = obs["age"], obs["male"]
    # symptoms: three-state; unknown (not documented) stays None
    s = obs["sym"]
    st = {"present": 1.0, "denied": -1.0}
    for c in BASIC_SYM + EXP_SYM:
        f[f"sym_{c}"] = st.get(s.get(c))
    f["hx_chest_pain"] = 1.0 if "chest_pain" in obs["hx"] else None
    q = obs["attrs"].get("quality")
    if q:
        f[f"cp_q_{q}"] = 1.0
        for o in ("pressure", "tightness", "heaviness", "burning", "pain"):
            f.setdefault(f"cp_q_{o}", None)
            if f[f"cp_q_{o}"] is None:
                f[f"cp_q_{o}"] = 0.0
    a = obs["attrs"]
    f["att_onset_h"], f["att_sudden"] = a.get("onset_h"), a.get("sudden")
    f["att_exertional"], f["att_persistent"] = a.get("exertional"), \
        a.get("persistent")
    f["att_pleuritic"], f["att_severity"] = a.get("pleuritic"), \
        a.get("severity")
    cp = f["sym_chest_pain"] == 1.0
    f["x_exertional_cp"] = 1.0 if cp and a.get("exertional") == 1.0 else (
        0.0 if f["sym_chest_pain"] is not None and a.get("exertional") is
        not None else None)
    rad = any(f[f"sym_rad_{r}"] == 1.0 for r in ("arm", "jaw", "shoulder",
                                                   "back"))
    f["x_rad_cp"] = (1.0 if cp and rad else 0.0) if obs["has_complaint"] \
        and f["sym_chest_pain"] is not None else None
    f["x_dyspnea_diaph"] = (1.0 if f["sym_dyspnea"] == 1.0 and
                            f["sym_diaphoresis"] == 1.0 else 0.0) \
        if obs["has_complaint"] and (f["sym_dyspnea"] is not None or
                                     f["sym_diaphoresis"] is not None) \
        else None
    f["x_n_assoc"] = float(sum(f[f"sym_{c}"] == 1.0 for c in (
        "dyspnea", "diaphoresis", "nausea", "vomiting", "dizziness",
        "syncope", "fatigue", "palpitations"))) if obs["sym"] else None
    # comorbidities (documented-only semantics)
    for c in ALL_COND:
        f[f"cm_{c}"] = obs["cond"].get(c)
    f["cm_ckd_stage"] = obs["ckd_stage"]
    has = obs["n_cond_rows"] > 0
    f["cm_other_count"] = float(obs["n_other"]) if has else None
    cnt = lambda cs: float(sum(obs["cond"].get(c) == 1.0 for c in cs)) \
        if has else None
    f["g_cardiovascular_n"] = cnt(("hypertension", "hyperlipidemia",
                                   "prior_cad", "heart_failure",
                                   "atrial_fibrillation", "pad", "stroke"))
    f["g_cardiometabolic_n"] = cnt(("hypertension", "diabetes",
                                    "hyperlipidemia", "obesity", "ckd"))
    f["g_atherosclerotic_n"] = cnt(("prior_cad", "pad", "stroke"))
    f["g_established_cardiac"] = (1.0 if cnt(("prior_cad", "heart_failure"))
                                  else 0.0) if has else None
    f["g_multi_risk"] = (1.0 if cnt(("hypertension", "diabetes",
                                     "hyperlipidemia", "smoker", "obesity",
                                     "ckd")) >= 3 else 0.0) if has else None
    # ECG: initial eligible ECG
    ecg = [(t, c) for t, c in obs["ecgs"] if 0 <= t <= cut]
    if ecg:
        comp = ecg[0][1]
        sv = lambda k: {"present": 1.0, "absent": 0.0}.get(comp.get(k))
        for n, k in {**ECG_BASIC, **ECG_EXP}.items():
            f[n] = sv(k)
        vals = [sv(k) for k in ISCH]
        f["ecg_ischemic_composite"] = 1.0 if any(v == 1.0 for v in vals) \
            else (0.0 if all(v == 0.0 for v in vals) else None)
        f["ecg_n_abnormal"] = float(sum(sv(k) == 1.0 for k in ABNORMAL))
        regs = [sv(f"region_{r}") for r in C.REGIONS]
        f["ecg_region_abnormal"] = None if all(v is None for v in regs) \
            else (1.0 if any(v == 1.0 for v in regs) else 0.0)
        if len(ecg) > 1:
            last = ecg[-1][1]
            ls = lambda k: {"present": 1.0, "absent": 0.0}.get(last.get(k))
            new = [k for k in ABNORMAL if ls(k) == 1.0 and sv(k) == 0.0]
            res = [k for k in ABNORMAL if sv(k) == 1.0 and ls(k) == 0.0]
            f["s_ecg_new_abn"] = 1.0 if new else 0.0
            f["s_ecg_resolved"] = 1.0 if res else 0.0
            lv = [ls(k) for k in ISCH]
            f["s_ecg_latest_ischemic"] = 1.0 if any(
                v == 1.0 for v in lv) else (0.0 if all(
                    v == 0.0 for v in lv) else None)
    # vitals: earliest eligible per type; serial = latest / change / interval
    first = {}
    for typ, lst in obs["vit"].items():
        e = _elig(lst, cut)
        if e:
            first[typ] = e[0]
            if len(e) > 1:
                a_, z = e[0], e[-1]
                short = {"heart_rate": "hr", "systolic_bp": "sbp",
                         "oxygen_saturation": "spo2"}.get(typ)
                if short:
                    f[f"s_{short}_latest"] = z[1]
                    f[f"s_{short}_delta"] = z[1] - a_[1]
                    f[f"s_{short}_interval"] = z[0] - a_[0]
    g = lambda t: first[t][1] if t in first else None
    f["v_hr"], f["v_sbp"], f["v_spo2"] = g("heart_rate"), g("systolic_bp"), \
        g("oxygen_saturation")
    f["v_dbp"], f["v_rr"], f["v_temp"] = g("diastolic_bp"), \
        g("respiratory_rate"), g("temperature")
    close = lambda a, b: a in first and b in first and \
        abs(first[a][0] - first[b][0]) <= PAIR_H
    if close("heart_rate", "systolic_bp") and first["systolic_bp"][1] > 0:
        f["v_shock_index"] = first["heart_rate"][1] / first["systolic_bp"][1]
    if close("systolic_bp", "diastolic_bp"):
        f["v_pulse_pressure"] = first["systolic_bp"][1] - \
            first["diastolic_bp"][1]
        f["v_map"] = (first["systolic_bp"][1]
                      + 2 * first["diastolic_bp"][1]) / 3.0
    return f


def research_features(obs: dict, *, allow_research=False,
                      reason_provenance_ok=False) -> dict:
    """Clinician-action / provenance-gated features. Research only."""
    if not allow_research:
        raise PermissionError("research features need allow_research=True")
    r = obs["research"]
    out = {"ord_troponin": float(any("rop" in str(t) or "cTn" in str(t)
                                     for t in r["labs"])),
           "ord_n_labs": float(len(r["labs"])),
           "img_n": float(len(r["imaging"])), "ecg_n": float(r["n_ecg"]),
           "ecg_t_first": r["t_first_ecg"],
           "inc_quintile": _f(r["income"])}
    if reason_provenance_ok:
        out["ar_text_present"] = float(r["reason"] is not None)
    elif r.get("reason") is not None and False:
        pass
    return out


def columns(groups, *, allow_research=False) -> list[str]:
    cols = []
    for g in groups:
        if g not in GROUPS:
            raise KeyError(f"unknown feature group {g!r} (research groups "
                           "are built by research_features only)")
        cols += GROUPS[g]
    bad = [c for c in cols if c.startswith(PROHIBITED_PREFIX)]
    assert not bad, bad
    return cols
