"""Structured extraction with Pydantic validation, adapted from Stage 2.

The JSON schema constrains generation, but the reply is still validated locally: Cohere's JSON-schema mode
ignores keywords such as minLength or minimum, and a reply can drift. One repair turn is allowed: the model
sees its own reply and the validation errors and returns a corrected object. A second failure raises
InvalidResponse (mapped to a 502 by the API), so a malformed object is never passed on.
"""
import json
import logging
import os

from pydantic import ValidationError

from .chat import complete
from .client import InvalidResponse

logger = logging.getLogger(__name__)
REPAIR_ATTEMPTS = 1
# Both configured chat models reason before answering, and unbounded thinking occasionally ran away: one live
# risk-factor extraction thought for 32 s and hit max_tokens before writing the JSON (502). Every structured call
# gets a bounded thinking budget unless the caller passes its own. COHERE_THINKING_BUDGET=0 omits the parameter
# (for a non-reasoning model that would reject it).
_BUDGET = int(os.getenv("COHERE_THINKING_BUDGET", "2048"))
DEFAULT_THINKING = {"type": "enabled", "token_budget": _BUDGET} if _BUDGET > 0 else None
_MAX_ERRORS = 8


def _decode(reply: str):
    if reply.startswith("```"):
        reply = reply.partition("\n")[2].rpartition("```")[0].strip()
    value, _ = json.JSONDecoder().raw_decode(reply)
    return value


def _problems(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "\n".join(f"- {'.'.join(str(part) for part in error['loc']) or '(root)'}: {error['msg']}"
                         for error in exc.errors()[:_MAX_ERRORS])
    return "- the reply was not a single valid JSON object"


def extract(text, schema, *, model, system, operation="structured extraction", max_tokens=12_000, **kwargs):
    """kwargs pass through to chat (e.g. thinking={"type": "enabled", "token_budget": n} for reasoning models,
    whose thinking tokens count against max_tokens)."""
    if DEFAULT_THINKING is not None:
        kwargs.setdefault("thinking", DEFAULT_THINKING)
    options = dict(temperature=0.0, max_tokens=max_tokens, **kwargs,
                   response_format={"type": "json_object", "json_schema": schema.model_json_schema()})
    messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]
    for attempt in range(REPAIR_ATTEMPTS + 1):
        reply = complete(messages, model=model, operation=operation if not attempt else f"{operation} (repair)",
                         **options)
        try:
            return schema.model_validate(_decode(reply))
        except ValueError as exc:  # json.JSONDecodeError and pydantic.ValidationError are both ValueErrors
            logger.warning("Cohere %s: reply failed validation (attempt %d)", operation, attempt + 1)
            if attempt == REPAIR_ATTEMPTS:
                kind = "did not match the response schema" if isinstance(exc, ValidationError) else "returned malformed JSON"
                raise InvalidResponse(f"Cohere {operation} {kind}") from None
            messages = messages + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": "Your reply could not be used:\n" + _problems(exc)
                 + "\nReturn the complete corrected JSON object for the original input, nothing else."},
            ]
    raise AssertionError("unreachable")
