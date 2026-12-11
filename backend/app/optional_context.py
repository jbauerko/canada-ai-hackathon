"""Bound and share optional presentation work across requests."""
from collections import OrderedDict
from concurrent.futures import Future
from hashlib import sha256
import json
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Callable, TypeVar

import httpx

from cohere_kit.client import optional_budget

T = TypeVar("T")
MAX_ENTRIES = 256
TTL_SECONDS = 600
BUDGET_SECONDS = 24
_lock = Lock()
_slots = BoundedSemaphore(2)
_cached = OrderedDict()
_in_flight = {}


class ContextBusy(RuntimeError):
    """The server has reached its concurrency limit for optional context."""


def cached_context(namespace: str, identity, generate: Callable[[], T]) -> T:
    key = (namespace, sha256(json.dumps(identity, sort_keys=True).encode()).digest())
    with _lock:
        hit = _cached.get(key)
        if hit is not None and hit[0] > monotonic():
            _cached.move_to_end(key)
            return hit[1]
        _cached.pop(key, None)
        pending = _in_flight.get(key)
        leader = pending is None
        if leader:
            if not _slots.acquire(blocking=False):
                raise ContextBusy("Optional context is busy. Try again shortly.")
            pending = _in_flight[key] = Future()

    if not leader:
        try:
            return pending.result(timeout=BUDGET_SECONDS + 1)
        except TimeoutError as exc:
            raise httpx.TimeoutException("Timed out waiting for optional context") from exc

    try:
        with optional_budget(BUDGET_SECONDS):
            value = generate()
        with _lock:
            _cached[key] = (monotonic() + TTL_SECONDS, value)
            if len(_cached) > MAX_ENTRIES:
                _cached.popitem(last=False)
        pending.set_result(value)
        return value
    except BaseException as exc:
        pending.set_exception(exc)
        raise
    finally:
        with _lock:
            del _in_flight[key]
            _slots.release()
