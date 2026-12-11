"""Generate a short overview from the case's documented factor labels."""
from __future__ import annotations

from functools import lru_cache

from .schemas import FactorOverview, RISK_FACTOR_LABELS

AGE_FACTOR = "age_over_65"
FACTOR_PHRASES = {
    "family_history_cad": "a family history of coronary artery disease",
    "prior_mi": "a prior myocardial infarction",
}


@lru_cache(maxsize=128)
def generate(factor_keys: tuple[str, ...]) -> FactorOverview:
    if not factor_keys:
        return FactorOverview(text=None, factor_keys=[])

    labels = {}
    for key in factor_keys:
        if key != AGE_FACTOR:
            label = RISK_FACTOR_LABELS[key]
            labels[FACTOR_PHRASES.get(key, label[0].lower() + label[1:])] = key
    age_keys = [AGE_FACTOR] if AGE_FACTOR in factor_keys else []
    if not labels:
        return FactorOverview(text=None, factor_keys=age_keys)
    phrases = list(labels)
    if len(phrases) > 2:
        listing = f"{', '.join(phrases[:-1])}, and {phrases[-1]}"
    else:
        listing = " and ".join(phrases)
    return FactorOverview(text=f"The chart documents {listing}.", factor_keys=list(labels.values()) + age_keys)
