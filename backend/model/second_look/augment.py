#!/usr/bin/env python3
"""
stage1/core/hdn/augment.py -- augmentations on CANONICAL OBSERVATIONS.

Every function maps an Obs to a new Obs (input untouched); features are
rebuilt from the edited Obs, so dependent features (counts, composites,
deltas) are recomputed -- never masked independently. Hidden = unknown
(never "denied"/0). Copies keep the source encounter id and label.

  hide(obs, groups)        groups: sym | cond | ecg | vit | serial
  mask_concepts(o,rng,p)   A11  complete symptom concepts (+ their clause
                           attributes when chest pain goes)
  thin_comorb(o,rng,p)     A16  documented conditions dropped -> unknown
  mask_ecg_partial(o,rng)  A17  region / conduction / Q first, then others
  thin_obs(o,rng,p)        A14  later repeated vitals / ECGs removed
  (A12 snapshots = features(obs, cutoff=h); A18 = hide(o,{"sym"}))
  v2_copies(obs, rng, cfg) the existing V2 recipe on Obs: copy 1 = a stage
                           pattern (S0 / S1 / S2), copies 2..K = random
                           group dropout with config probabilities
HDN-safe: stdlib only.
"""

import random
from dataclasses import dataclass, field

STAGES = ("S0", "S1", "S2")
STAGE_HIDE = {"S0": {"vit", "ecg"}, "S1": {"ecg", "serial"},
              "S2": {"serial"}}


@dataclass(frozen=True)
class MissProbs:
    ecg: float = 0.30            # same clinical-judgement values as V2
    vital_each: float = 0.10
    comorb: float = 0.20
    symptom_each: float = 0.10


@dataclass(frozen=True)
class AugCfg:
    n_copies: int = 3
    original_weight: float = 0.5
    miss: MissProbs = field(default_factory=MissProbs)


def hide(o: dict, groups) -> dict:
    o = dict(o)
    if "sym" in groups:
        o.update(sym={}, hx=set(), attrs={}, has_complaint=False)
    if "cond" in groups:
        o.update(cond={}, n_cond_rows=0, ckd_stage=None, n_other=0)
    if "ecg" in groups:
        o["ecgs"] = []
    if "vit" in groups:
        o["vit"] = {}
    if "serial" in groups:
        o["vit"] = {k: v[:1] for k, v in o["vit"].items()}
        o["ecgs"] = o["ecgs"][:1]
    return o


def mask_concepts(o: dict, rng: random.Random, p: float) -> dict:
    o = dict(o)
    sym = dict(o["sym"])
    dropped = [c for c in sym if rng.random() < p]
    for c in dropped:
        del sym[c]
    o["sym"] = sym
    if "chest_pain" in dropped:
        o["attrs"] = {}
        o["hx"] = set(h for h in o["hx"] if h != "chest_pain")
        for r in ("rad_arm", "rad_jaw", "rad_shoulder", "rad_back"):
            sym.pop(r, None)
    return o


def thin_comorb(o: dict, rng: random.Random, p: float) -> dict:
    o = dict(o)
    cond = {c: v for c, v in o["cond"].items() if rng.random() >= p}
    o["n_cond_rows"] = max(0, o["n_cond_rows"] - (len(o["cond"]) - len(cond)))
    if "ckd" not in cond:
        o["ckd_stage"] = None
    o["cond"] = cond
    return o


def mask_ecg_partial(o: dict, rng: random.Random, p_region=0.6,
                     p_conduction=0.5, p_q=0.3, p_other=0.15) -> dict:
    o = dict(o)
    out = []
    for t, comp in o["ecgs"]:
        c = {}
        for k, v in comp.items():
            p = (p_region if k.startswith("region_") else
                 p_conduction if k in ("lbbb", "rbbb", "av_block") else
                 p_q if k == "q" else p_other)
            if rng.random() >= p:
                c[k] = v
        out.append((t, c))
    o["ecgs"] = out
    return o


def thin_obs(o: dict, rng: random.Random, p: float) -> dict:
    o = dict(o)
    o["vit"] = {k: v[:1] + [x for x in v[1:] if rng.random() >= p]
                for k, v in o["vit"].items()}
    o["ecgs"] = o["ecgs"][:1] + [x for x in o["ecgs"][1:]
                                 if rng.random() >= p]
    return o


def random_dropout(o: dict, rng: random.Random, m: MissProbs) -> dict:
    g = set()
    if rng.random() < m.ecg:
        g.add("ecg")
    if rng.random() < m.comorb:
        g.add("cond")
    o = hide(o, g)
    o = mask_concepts(o, rng, m.symptom_each)
    vit = {k: v for k, v in o["vit"].items() if rng.random() >= m.vital_each}
    return {**o, "vit": vit}


def v2_copies(obs: list[dict], rng: random.Random, cfg: AugCfg) -> list:
    """-> list of copy sets (each a list of Obs aligned with `obs`)."""
    sets = []
    for c in range(cfg.n_copies):
        cs = []
        for o in obs:
            if c == 0:
                cs.append(hide(o, STAGE_HIDE[STAGES[rng.randrange(3)]]))
            else:
                cs.append(random_dropout(o, rng, cfg.miss))
        sets.append(cs)
    return sets
