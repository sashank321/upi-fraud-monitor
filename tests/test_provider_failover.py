import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from hosted_agent import HostedModel
from orchestration import COORDINATOR, PaymentOrchestrator, ReviewProviderPool
from specialists import LIGHTNING, PROVIDER_URLS


class ProviderFailoverTest(unittest.TestCase):
    def setUp(self):
        self.primary = HostedModel(PROVIDER_URLS["gemini"], "gemini-test", "private-primary")
        self.backup = HostedModel(PROVIDER_URLS["nvidia"], LIGHTNING, "private-backup")

    def test_switches_to_another_key_without_exposing_secrets(self):
        pool = ReviewProviderPool({COORDINATOR: self.backup}, ["private-standby"])
        index, provider = pool.attempts(COORDINATOR)[0]
        pool.failed(COORDINATOR, index, provider, "HTTP 403")
        index, provider = pool.attempts(COORDINATOR)[0]
        self.assertEqual(provider.api_key, "private-standby")
        pool.succeeded(COORDINATOR, index, provider)
        snapshot = pool.snapshot()
        self.assertEqual(snapshot["events"][0]["reason"], "HTTP 403")
        self.assertEqual(snapshot["agents"][0]["credential"], "nvidia-standby-1")
        self.assertNotIn("private-", json.dumps(snapshot))

    def test_failed_review_retries_with_correct_provider_credentials(self):
        with patch.dict("os.environ", {"UPI_NVIDIA_STANDBY_KEYS": "[]"}):
            worker = PaymentOrchestrator(None, self.backup,
                                         SimpleNamespace(models={"verification-coach": self.primary}))
        failure = HTTPError("https://example.test", 429, "limited", {}, None)
        with patch.object(worker, "request_assessment", side_effect=[failure, {"decision": "uncertain"}]) as request:
            result = worker.assess("verification-coach", "review", {}, [], "Review", time.monotonic() + 30)
        self.assertEqual(result["decision"], "uncertain")
        self.assertEqual(request.call_args_list[1].args[0], self.backup)
        self.assertEqual(worker.pool.snapshot()["events"][0]["current"]["provider"], "nvidia")

    def test_cooldown_expires_and_all_failures_are_unavailable(self):
        now = [10.0]
        pool = ReviewProviderPool({COORDINATOR: self.backup}, clock=lambda: now[0])
        index, provider = pool.attempts(COORDINATOR)[0]
        pool.failed(COORDINATOR, index, provider, "TimeoutError")
        self.assertEqual(pool.attempts(COORDINATOR), [])
        now[0] = 71.0
        self.assertEqual(len(pool.attempts(COORDINATOR)), 1)
        self.assertEqual(pool.snapshot()["agents"][0]["status"], "retry due")
