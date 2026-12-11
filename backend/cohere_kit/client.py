"""Shared client and response handling, adapted from Stage 2's client and cohere_utils."""
from __future__ import annotations

import base64
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

import cohere
import httpx
from cohere.core import ApiError, ParsingError
from cohere.errors import TooManyRequestsError

logger = logging.getLogger(__name__)
REQUEST_OPTIONS = {"max_retries": 0}
_deadline: ContextVar[float | None] = ContextVar("optional_context_deadline", default=None)


@contextmanager
def optional_budget(seconds: float):
    token = _deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)


def request_options():
    deadline = _deadline.get()
    if deadline is None:
        return REQUEST_OPTIONS
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise httpx.TimeoutException("Optional context exceeded its time budget")
    # 20s headroom for the heavier structured calls (guidance narrative, next
    # steps): a single reasoning chat must fit inside the 24s budget, and the
    # old 12s cap timed them out (ReadTimeout -> 504) before they could reply.
    return {**REQUEST_OPTIONS, "timeout": min(remaining, 20.0)}


@lru_cache(maxsize=4)
def get_client(timeout: float = 45) -> cohere.ClientV2:
    return cohere.ClientV2(timeout=timeout)


class InvalidResponse(ValueError):
    """Cohere returned a successful HTTP response with unusable output."""


def call(operation, fn, *, retry_timeout=False):
    for attempt in range(3):
        started = time.monotonic()
        try:
            result = fn()
        except (TooManyRequestsError, httpx.TimeoutException) as exc:
            retry = attempt < (1 if isinstance(exc, httpx.TimeoutException) else 2)
            retry = retry and _deadline.get() is None and (retry_timeout or isinstance(exc, TooManyRequestsError))
            logger.warning("Cohere %s: %s after %.1fs; retrying=%s",
                           operation, type(exc).__name__, time.monotonic() - started, retry)
            if not retry:
                raise
            time.sleep(2 ** attempt)
        except (ApiError, ParsingError, httpx.RequestError) as exc:
            logger.warning("Cohere %s: %s (status=%s) after %.1fs",
                           operation, type(exc).__name__, getattr(exc, "status_code", None),
                           time.monotonic() - started)
            raise
        else:
            logger.info("Cohere %s completed in %.1fs", operation, time.monotonic() - started)
            return result
    raise AssertionError("unreachable")


def text_of(response) -> str:
    if response.finish_reason == "MAX_TOKENS":
        raise InvalidResponse("Cohere response reached its token limit")
    text = "\n".join(block.text for block in response.message.content or [] if block.type == "text").strip()
    if not text:
        raise InvalidResponse("Cohere response contained no text")
    return text


def image_data(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
