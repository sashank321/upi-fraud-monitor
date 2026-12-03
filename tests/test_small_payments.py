from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from autonomous_store import AutonomousStore, SMALL_PAYMENT_WINDOW_SECONDS
from laya_decisions import SHADOW_POLICY
from operations import ledger_status
from payments import PaymentError


class SmallPaymentTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = AutonomousStore(Path(temporary.name) / "payments.sqlite3", max_pending=1)

    def test_exact_boundary_and_queue_independence(self):
        boundary, _ = self.store.transfer("canteen", 25000, "boundary")
        for payee, amount, key in [("new-recipient", 1000, "first-payment"), ("rent", 24999, "under-boundary")]:
            with self.subTest(amount=amount):
                reference, created = self.store.transfer(payee, amount, key)
                self.assertTrue(created)
                self.assertEqual(self.store.receiver_receipt(reference, payee)["credit_status"], "credited")
                case = self.store.dialogue(reference)
                self.assertEqual((case["status"], case["considered_hold"]), ("settled", False))
                self.assertTrue(case["turns"][0]["assessment"]["model_skipped"])
                self.assertIsNone(case["turns"][0]["model"])
                self.assertEqual(self.store.transfer(payee, amount, key), (reference, False))
        self.assertEqual(self.store.queue_status()["pending"], 1)
        self.assertEqual(self.store.claim_run("screening")[0], boundary)
        self.assertEqual(self.store.shadow_summary(SHADOW_POLICY)["screenings"], 0)
        self.assertTrue(ledger_status(self.store.path)["balanced"])

    def test_sender_safety_reports_return_small_payments_without_inference(self):
        reported, _ = self.store.transfer("new-recipient", 1000, "report", safety_signals=["pay_to_receive"])
        followup, _ = self.store.transfer("new-recipient", 1001, "followup")
        for reference in (reported, followup):
            case = self.store.dialogue(reference)
            self.assertEqual(case["status"], "cancelled")
            self.assertTrue(case["safety_review"])
            self.assertEqual(self.store.receiver_receipt(reference, "new-recipient")["credit_status"], "not_credited")
            self.assertTrue(case["turns"][0]["assessment"]["model_skipped"])
            with self.assertRaisesRegex(PaymentError, "safety review"):
                self.store.retry_reversed(reference, "new-recipient", case["amount"], True, "sender")
        self.assertIsNone(self.store.claim_run())
        self.assertTrue(ledger_status(self.store.path)["balanced"])

    def test_rolling_limit_is_atomic_across_recipients_and_idempotent(self):
        now = time.time()
        payees = ("canteen", "rent", "new-recipient")

        def submit(index):
            try:
                return self.store.transfer(payees[index % len(payees)], 24999, f"request-{index}")[0]
            except PaymentError as error:
                self.assertEqual(error.status, 409)
                return None

        with patch("autonomous_store.time.time", return_value=now), ThreadPoolExecutor(max_workers=12) as workers:
            references = list(workers.map(submit, range(12)))
            self.assertEqual(sum(bool(ref) for ref in references), 10)
            successful = next(index for index, ref in enumerate(references) if ref)
            self.assertEqual(submit(successful), references[successful])
        with patch("autonomous_store.time.time", return_value=now + SMALL_PAYMENT_WINDOW_SECONDS):
            self.assertIsNotNone(submit(13))
        self.assertTrue(ledger_status(self.store.path)["balanced"])

    def test_small_payments_still_obey_sender_controls(self):
        self.store.change_controls("limits", "sender", expected_revision=0,
                                   limits={"per_payment": 1500, "daily": None, "recipients": {}})
        with self.assertRaisesRegex(PaymentError, "per-payment limit"):
            self.store.transfer("rent", 1600, "over-limit")
        self.store.change_controls("pause", "sender")
        with self.assertRaisesRegex(PaymentError, "paused"):
            self.store.transfer("rent", 1000, "paused")
