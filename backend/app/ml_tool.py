"""Mock Stage 1 scorer: hand-tuned logistic-style model over the tracked
factor keys + age/sex. Same shape the real exported artifact must satisfy.

Imputation ("missing data is uncertainty, never silence"): a factor the notes
never mention is filled with its population-average expected contribution
(prevalence * weight) and lands in imputed_fields, widening the CI. A factor
explicitly denied in a note contributes 0 (known absent). Known-present
factors contribute their full weight.
"""
from __future__ import annotations

import math

from .schemas import Driver, PatientCase, RiskAssessment, utcnow

# log-odds weight per factor key when present, and assumed population
# prevalence used to impute never-mentioned factors
WEIGHTS: dict[str, float] = {
    "smoking": 0.9,
    "diabetes": 0.8,
    "hypertension": 0.7,
    "hyperlipidemia": 0.6,
    "family_history_cad": 0.9,
    "prior_mi": 1.2,
    "obesity": 0.5,
    "ckd": 0.6,
    "age_over_65": 1.0,
    "alcohol_use": 0.4,
}
PREVALENCE: dict[str, float] = {
    "smoking": 0.25,
    "diabetes": 0.15,
    "hypertension": 0.30,
    "hyperlipidemia": 0.30,
    "family_history_cad": 0.15,
    "prior_mi": 0.08,
    "obesity": 0.30,
    "ckd": 0.12,
    "age_over_65": 0.20,
    "alcohol_use": 0.20,
}

INTERCEPT = -3.5
AGE_WEIGHT_PER_YEAR_OVER_55 = 0.03
IMPUTED_AGE = 60  # years, used when age is unknown
MALE_SEX_TERM = 0.3
IMPUTED_SEX_TERM = 0.15  # midpoint of male/female terms

BASE_SE = 0.45  # log-odds standard error
SE_PER_IMPUTED = 0.35  # added per unknown input
Z_95 = 1.96


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


def assess(case: PatientCase) -> RiskAssessment:
    """Score the case and explain the drivers (|contribution| desc)."""
    drivers: list[Driver] = []
    imputed: list[str] = []
    z = INTERCEPT

    # demographics
    if case.profile.age is not None:
        age = case.profile.age
        term = AGE_WEIGHT_PER_YEAR_OVER_55 * (age - 55)
        drivers.append(Driver(feature="age", contribution=round(term, 4), value=age))
    else:
        age = IMPUTED_AGE
        term = AGE_WEIGHT_PER_YEAR_OVER_55 * (age - 55)
        drivers.append(Driver(feature="age", contribution=term, value=None))
        imputed.append("age")
    z += term

    if case.profile.sex == "male":
        drivers.append(Driver(feature="sex", contribution=MALE_SEX_TERM, value=True))
        z += MALE_SEX_TERM
    elif case.profile.sex == "female":
        drivers.append(Driver(feature="sex", contribution=0.0, value=False))
    else:
        drivers.append(Driver(feature="sex", contribution=IMPUTED_SEX_TERM, value=None))
        z += IMPUTED_SEX_TERM
        imputed.append("sex")

    # tracked factors: present / explicitly denied / never mentioned
    for factor in case.risk_factors:
        weight = WEIGHTS[factor.key]
        if factor.present:
            term = weight
            value: bool | None = True
        elif factor.quote is not None:  # explicit denial in a note
            term = 0.0
            value = False
        else:  # unknown -> impute expected contribution
            term = PREVALENCE[factor.key] * weight
            value = None
            imputed.append(factor.key)
        if term != 0.0:
            drivers.append(Driver(feature=factor.key, contribution=round(term, 4), value=value))
        z += term

    drivers.sort(key=lambda d: abs(d.contribution), reverse=True)

    se = BASE_SE + SE_PER_IMPUTED * len(imputed)
    score = _sigmoid(z)
    ci_lower = max(0.0, _sigmoid(z - Z_95 * se))
    ci_upper = min(1.0, _sigmoid(z + Z_95 * se))

    return RiskAssessment(
        score=round(score, 4),
        ci_lower=round(ci_lower, 4),
        ci_upper=round(ci_upper, 4),
        drivers=drivers,
        imputed_fields=imputed,
        model="mock",
        assessed_at=utcnow(),
    )
