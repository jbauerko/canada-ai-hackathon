"""Stage 1 model tool: load the exported artifact, score features, explain drivers.

TODO(implementation):
- [ ] Load the exported Stage 1 artifact from EXPORTED_MODEL_PATH
- [ ] predict(features) -> RiskResult { score, ci, drivers, imputed_fields }
- [ ] Confidence intervals from the real model (ensemble/bootstrap variance)
- [ ] Feature drivers (SHAP or coefficient contributions)
"""
