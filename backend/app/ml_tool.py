"""Stage 1 model tool: thin facade over app.scoring (kept for import stability).

The scorer is whatever scorer app.scoring selects: the real exported model at
backend/models/stage1/manifest.json when present, otherwise the hand-tuned
mock at backend/models/mock/manifest.json. Same RiskAssessment shape either
way; see docs/model-plugin.md.
"""
from __future__ import annotations

from .scoring import assess, missing_inputs, model_info, reload_model, what_if

__all__ = ["assess", "missing_inputs", "model_info", "reload_model", "what_if"]
