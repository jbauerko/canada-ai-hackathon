"""Bound and share optional presentation work across requests."""
from collections import OrderedDict
from concurrent.futures import Future
from hashlib import sha256
import json
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Any, Callable, TypeVar

from pydantic import BaseModel

import httpx

from cohere_kit.client import optional_budget

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)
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


def persisted_context(store: Any, case_id: str, namespace: str, identity, model: type[M],
                      generate: Callable[[], M]) -> M:
    """cached_context backed by the patient database: a payload generated from the same inputs is read back from
    SQLite (surviving restarts), otherwise it is generated once and stored. Mock output is never stored, so adding
    a model key later is not hidden behind a cached placeholder."""
    fingerprint = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    if store is not None:
        payload = store.cached_context(case_id, namespace, fingerprint)
        if payload is not None:
            try:
                return model.model_validate_json(payload)
            except ValueError:
                pass  # a payload from an older schema is regenerated below
    value = cached_context(namespace, identity, generate)
    if store is not None and getattr(value, "model", None) != "mock":
        store.save_context(case_id, namespace, fingerprint, value.model_dump_json())
    return value
