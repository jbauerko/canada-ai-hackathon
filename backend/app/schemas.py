"""Contracts go here: PatientFeatures, PatientCase, RiskResult, stage enums.

TODO(implementation): define the Pydantic types agreed in planning —
three-stage pipeline (A: risk factors/demographics, B: reason for arrival,
C: diagnostics), provenance-carrying feature entries, and the ML tool's
return shape { score, ci_lower, ci_upper, drivers[], imputed_fields[] }.
"""
