from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from autonomous_store import AutonomousStore, SMALL_PAYMENT_WINDOW_SECONDS
from laya_decisions import LayaDecisionEngine, MODEL, REVISION, SCREENING_POLICY, SHADOW_POLICY
from operations import ledger_status
from payments import PaymentError


class SmallPaymentTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = AutonomousStore(Path(temporary.name) / "payments.sqlite3", max_pending=1)

    def test_exact_boundary_and_queue_independence(self):
        boundary, _ = self.store.transfer("canteen", 25000, "boundary")
        for payee, amount, key in [("rent", 1000, "first-payment"), ("canteen", 24999, "under-boundary")]:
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

    def test_small_payment_to_concentrated_recipient_cannot_skip_screening(self):
        reference, _ = self.store.transfer("new-recipient", 1000, "burst")
        case = self.store.dialogue(reference)
        self.assertEqual(case["status"], "screening")
        self.assertIn("recent burst", case["hold_reasons"][0])
        self.assertEqual(self.store.transfer("new-recipient", 1000, "burst"), (reference, False))
        self.assertEqual(self.store.receiver_receipt(reference, "new-recipient")["credit_status"], "pending")
        claimed, token = self.store.claim_run("screening")
        self.assertEqual(reference, claimed)
        result = {"model": MODEL, "revision": REVISION,
                  "answer": {"choice": "clear", "probabilities": {"clear": .99, "hold": .01}}}
        turn = LayaDecisionEngine.validate(result, "screen", case)
        self.assertEqual(turn["decision"], "hold")
        self.assertEqual(turn["assessment"]["screening_policy"], SCREENING_POLICY)
        self.assertTrue(self.store.publish_turn(reference, token, {**turn, "audience": "Panel"}))
        self.assertEqual(self.store.dialogue(reference)["phase"], "deliberating")
        self.store.cancel_pending(reference, "sender")
        self.assertTrue(ledger_status(self.store.path)["balanced"])
        self.assertEqual(self.store.view("sender")["account"]["reserved"], 0)

    def test_full_queue_does_not_relax_a_small_payment_warning(self):
        self.store.transfer("canteen", 25000, "queued")
        with self.assertRaises(PaymentError) as failure:
            self.store.transfer("new-recipient", 24999, "burst")
        self.assertEqual(failure.exception.status, 503)
        self.assertEqual(self.store.view("sender")["account"]["reserved"], 25000)
        self.assertEqual(self.store.view("receiver", "new-recipient")["transfers"], [])
        self.assertTrue(ledger_status(self.store.path)["balanced"])

    def test_distinct_payers_and_concentration_both_required(self):
        now = time.time()
        with self.store.transaction() as db:
            db.executemany("INSERT INTO prior_payments VALUES (?, 'rent', 5000, ?)",
                           [(f"prior-{i}", now - 7200) for i in range(7)]
                           + [(f"fresh-{i % 4}", now - i * 45) for i in range(15)])
        first, _ = self.store.transfer("rent", 24999, "steady")
        case = self.store.dialogue(first)
        self.assertEqual(case["recipient_activity"]["distinct_senders_30m"], 4)
        self.assertEqual(case["recipient_activity"]["distinct_senders"], 11)
        self.assertEqual(case["status"], "settled")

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
        # Keep the independently tested high-velocity recipient out of the budget-only workload.
        payees = ("canteen", "rent")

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
