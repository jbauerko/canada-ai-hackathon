"""Regression coverage for concurrent optional context requests."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import TestCase, mock
from uuid import uuid4

from app import optional_context
from cohere_kit.client import optional_budget, request_options


class OptionalContextTests(TestCase):
    def test_identical_requests_share_a_single_call_and_reuse_the_result(self):
        entered, waiting, release = Event(), Event(), Event()
        identity = [uuid4().hex, "en", 0.5]

        def generate():
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test did not release the generator")
            return "result"

        generate = mock.Mock(side_effect=generate)
        original_result = optional_context.Future.result

        def await_pending(future, *args, **kwargs):
            waiting.set()
            return original_result(future, *args, **kwargs)

        with ThreadPoolExecutor(max_workers=2) as pool, mock.patch.object(
            optional_context.Future, "result", await_pending
        ):
            a = pool.submit(optional_context.cached_context, "test", identity, generate)
            b = None
            try:
                self.assertTrue(entered.wait(5))
                b = pool.submit(optional_context.cached_context, "test", identity, generate)
                self.assertTrue(waiting.wait(5))
                generate.assert_called_once()
            finally:
                release.set()
            self.assertEqual(original_result(a, timeout=5), "result")
            self.assertEqual(original_result(b, timeout=5), "result")

        self.assertEqual(optional_context.cached_context("test", identity, generate), "result")
        generate.assert_called_once()

    def test_failure_can_be_retried_and_changed_evidence_has_its_own_key(self):
        identity = uuid4().hex
        generate = mock.Mock(side_effect=[ValueError("bad response"), "valid", "updated"])
        with self.assertRaises(ValueError):
            optional_context.cached_context("test", [identity, "old"], generate)
        self.assertEqual(optional_context.cached_context("test", [identity, "old"], generate), "valid")
        self.assertEqual(optional_context.cached_context("test", [identity, "new"], generate), "updated")
        self.assertEqual(generate.call_count, 3)

    def test_optional_budget_limits_upstream_timeout_only_inside_scope(self):
        self.assertNotIn("timeout", request_options())
        with optional_budget(2):
            options = request_options()
            self.assertEqual(options["max_retries"], 0)
            self.assertGreater(options["timeout"], 0)
            self.assertLessEqual(options["timeout"], 2)
        self.assertNotIn("timeout", request_options())
