from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from random import Random
import re
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import patch

from app import Handler
from autonomous_store import COOLING_SECONDS, AutonomousStore
from demo_auth import DemoAuth
from laya_decisions import screening_context
from operations import ledger_status
from orchestration import PaymentOrchestrator
from payer_checks import ConfirmationNeeded, NEW_DEVICE_LIMIT_PAISE, payer_facts
from payments import PaymentError
from types import SimpleNamespace

SURE = {"own_choice": True}


class PayerCheckTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = AutonomousStore(Path(folder.name) / "checks.sqlite3")
        self.worker = PaymentOrchestrator(self.store, None, SimpleNamespace(models={}), None)

    def pay(self, payee, amount, key="key", answers=None, **options):
        reference, _ = self.store.transfer(payee, amount, key, answers=answers or {}, **options)
        self.worker.run_next()
        return reference

    def asked(self, *args, **options):
        with self.assertRaises(ConfirmationNeeded) as caught:
            self.pay(*args, **options)
        self.assertEqual(caught.exception.status, 428)
        self.assertEqual(self.store.view("sender")["account"], {**self.store.view("sender")["account"], "available": 10000000, "reserved": 0})
        return caught.exception.details["needs"], [fact["code"] for fact in caught.exception.details["facts"]]

    def test_only_the_bank_reads_the_short_note(self):
        reference = self.pay("new-recipient", 45000, answers={"own_choice": True}, scenario="reported_account")
        note = self.store.dialogue(reference)["bank_note"]
        self.assertTrue(note.startswith("Danger signs: 3 people reported the recipient as a scam in the last 90 days"))
        for view in (self.store.view("sender"), self.store.view("receiver", "new-recipient")):
            self.assertNotIn("Danger signs", str(view))

    def test_ordinary_payments_are_never_interrupted(self):
        for key, payee, amount in (("tea", "canteen", 4000), ("lunch", "canteen", 45000), ("first", "rent", 90000)):
            with self.subTest(key=key):
                self.assertEqual(self.store.dialogue(self.pay(payee, amount, key))["status"], "settled")

    def test_payer_is_told_why_and_asked_before_money_moves(self):
        self.assertEqual(self.asked("canteen", 1000000), (["own_choice"], ["large"]))
        self.assertEqual(self.asked("rent", 250000), (["own_choice"], ["large", "first_payment"]))
        self.assertEqual(self.asked("rent", 4000, scenario="reported_account"), (["own_choice"], ["reported", "first_payment", "new_account"]))
        self.assertEqual(self.asked("canteen", 4000, scenario="new_device"), (["password"], ["new_device"]))
        self.assertEqual(self.asked("canteen", 400000, scenario="new_device"), (["password", "own_choice"], ["new_device", "large"]))
        for answer in ({"own_choice": False}, {"own_choice": "yes"}, {"own_choice": 1}, {"other": True}):
            with self.subTest(answer=answer):
                self.asked("canteen", 1000000, answers=answer)

    def test_confirmed_unusual_payment_is_credited_without_reviewers(self):
        reference = self.pay("canteen", 1000000, answers=SURE)
        case = self.store.dialogue(reference)
        self.assertEqual((case["status"], len(case["turns"])), ("settled", 1))
        self.assertIn("own choice", case["turns"][0]["summary"])

    def test_large_unusual_payment_waits_and_can_be_stopped(self):
        for action in ("wait", "cancel", "report"):
            with self.subTest(action=action):
                self.store = AutonomousStore(self.store.path.with_name(action + ".sqlite3"))
                self.worker.store = self.store
                reference = self.pay("canteen", 4500000, answers=SURE)
                case = self.store.dialogue(reference)
                self.assertEqual((case["status"], case["cooling_off"]), ("held", True))
                self.assertAlmostEqual(case["release_after"], time.time() + COOLING_SECONDS, delta=3)
                self.store.expire()
                self.assertEqual(self.store.receiver_receipt(reference, "canteen")["credit_status"], "pending")
                self.assertIsNone(self.store.claim_run())
                if action == "cancel":
                    self.store.cancel_pending(reference, "sender")
                elif action == "report":
                    self.store.report_concern("canteen", ["impersonation_pressure"], "report")
                with patch("autonomous_store.time.time", return_value=time.time() + COOLING_SECONDS + 1):
                    self.store.expire()
                    self.store.expire()
                self.assertEqual(self.store.receiver_receipt(reference, "canteen")["credit_status"], "credited" if action == "wait" else "not_credited")
                state = ledger_status(self.store.path)
                self.assertTrue(state["balanced"] and not state["reserved_paise"])

    def test_waiting_payments_do_not_block_other_people(self):
        for number in range(3):
            self.pay("canteen", 3000000, f"large-{number}", answers=SURE)
        self.store.max_pending = 1
        self.assertEqual(self.store.dialogue(self.pay("rent", 45000, "small"))["status"], "settled")

    def test_a_new_shop_is_not_questioned_but_a_woken_account_is(self):
        self.assertEqual(self.asked("rent", 4000, scenario="woken_account"), (["own_choice"], ["asleep", "first_payment"]))
        reference = self.pay("canteen", 4000, "new shop", scenario="new_account")  # No answers were needed.
        self.assertEqual(self.store.dialogue(reference)["status"], "settled")
        reference = self.pay("rent", 4000, "woken", answers=SURE, scenario="woken_account")
        case = self.store.dialogue(reference)
        self.assertEqual(case["status"], "settled")
        self.assertIn("unused for 150 days", case["bank_note"].split("Looks normal")[0])

    def test_confirmation_does_not_clear_a_reported_account(self):
        reference = self.pay("rent", 45000, answers=SURE, scenario="reported_account")
        case = self.store.dialogue(reference)
        self.assertEqual((case["status"], case["return_reason"]), ("cancelled", "rules"))

    def test_every_warning_is_asked_about_before_money_moves(self):
        """The rules return an unconfirmed warning, so a payer must never meet one without being asked."""
        rng, kinds = Random(5), set()
        for _ in range(4000):
            usual, amount = rng.choice((5000, 20000, 48500, 90000, 400000)), rng.randrange(100, 3000000)
            known, recent = rng.random() < .5, rng.randrange(0, 14)
            to_recipient = rng.randrange(0, recent + 1)
            evidence = {"sender_history": {"prior_payments": rng.randrange(0, 40), "median_paise": usual, "recipient_median_paise": rng.randrange(1000, 500000) if known else None,
                                           "first_payment_to_recipient": not known, "recipient_prior_payments": rng.randrange(1, 9) if known else 0, "recent_payments_10m": recent,
                                           "recent_amount_paise_10m": recent * rng.randrange(1000, 90000), "largest_recent_payment_paise": rng.randrange(0, 90000), "recent_distinct_recipients_10m": rng.randrange(0, 4),
                                           "recent_payments_to_recipient_10m": to_recipient, "recent_amount_to_recipient_paise_10m": to_recipient * rng.randrange(1000, 90000),
                                           "smallest_recent_payment_to_recipient_paise": rng.randrange(100, 90000) if to_recipient else None},
                        "recipient_activity": {"distinct_senders": rng.randrange(0, 12), "distinct_senders_30m": rng.randrange(0, 8)},
                        "context": {"device": {"recognised": rng.random() < .8}, "recipient_account": {"age_days": rng.randrange(1, 900), "scam_reports_90d": 0}}}
            warnings = screening_context({**evidence, "amount": amount})[2]
            if len(warnings) == 1:  # Alone, so no other warning can hide a missing question.
                kinds.add(warnings[0])
                self.assertTrue(any(fact["code"] != "new_device" for fact in payer_facts(evidence, amount)), evidence)
        source = (Path(__file__).parents[1] / "laya_decisions.py").read_text(encoding="utf-8")
        self.assertEqual(kinds, set(re.findall(r'reasons\.append\("([^"]+)"\)', source)))

    def test_new_phone_is_limited_not_refused(self):
        first = self.pay("canteen", 40000, "a", scenario="new_device", device_confirmed=True)
        self.assertEqual(self.store.dialogue(first)["status"], "settled")
        with self.assertRaisesRegex(PaymentError, "still send ₹4,600. Use your usual phone"):
            self.pay("canteen", 470000, "b", answers=SURE, scenario="new_device", device_confirmed=True)
        self.pay("canteen", 460000, "c", answers=SURE, scenario="new_device", device_confirmed=True)
        with self.assertRaisesRegex(PaymentError, "still send ₹0"):
            self.pay("canteen", 100, "d", scenario="new_device", device_confirmed=True)
        self.assertEqual(self.store.dialogue(self.pay("canteen", 4000, "usual phone", answers=SURE))["status"], "settled")
        with patch("payments.time.time", return_value=time.time() + 86500):
            self.store.transfer("canteen", 40000, "next day", scenario="new_device", answers={}, device_confirmed=True)

    def test_simultaneous_payments_cannot_exceed_the_new_phone_limit(self):
        def pay(number):
            try:
                self.store.transfer("canteen", 100000, f"race-{number}", scenario="new_device", answers=SURE, device_confirmed=True)
                return 100000
            except PaymentError:
                return 0
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(pay, range(8))), NEW_DEVICE_LIMIT_PAISE)

    def test_repeat_of_a_confirmed_request_returns_the_same_payment(self):
        reference = self.pay("canteen", 1000000, answers=SURE)
        self.assertEqual(self.store.transfer("canteen", 1000000, "key", answers={}), (reference, False))

    def test_a_scam_report_beats_every_confirmation(self):
        self.store.report_concern("canteen", ["remote_access"], "report")
        reference, _ = self.store.transfer("canteen", 1000000, "key", answers=SURE)
        self.assertEqual(self.store.dialogue(reference)["status"], "cancelled")

    def test_browser_requests_must_answer_and_use_the_real_password(self):
        signins = self.store.path.with_suffix(".signins.json")
        auth = DemoAuth(self.store, signins)
        passwords = json.loads(signins.read_text())
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, store=self.store, auth=auth, model=None, public_url=None, openbot_url=None))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        token, _ = auth.sign_in("sender", passwords["sender"], None)

        def send(key, amount, scenario="usual", **extra):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                connection.request("POST", "/api/transfers", json.dumps({"payee": "canteen", "amount": amount, "scenario": scenario, **extra}),
                                   {"Content-Type": "application/json", "Origin": origin, "Cookie": auth.cookie(token), "Idempotency-Key": key})
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        with patch.object(Handler, "log_message"):
            status, body = send("a", 1000000)
            self.assertEqual((status, body["needs"], body["facts"][0]["code"]), (428, ["own_choice"], "large"))
            self.assertEqual(send("a", 1000000, answers=SURE)[0], 201)
            self.assertEqual(send("b", 4000, "new_device")[1]["needs"], ["password"])
            self.assertEqual(send("b", 4000, "new_device", answers={"password": "wrong-password"})[0], 401)
            self.assertEqual(send("b", 4000, "new_device", answers={"device_confirmed": True})[0], 428)
            self.assertEqual(send("b", 4000, "new_device", answers={"password": passwords["sender"]})[0], 201)
            for answers in ("yes", [], None, 5):
                self.assertEqual(send("c", 4000, answers=answers)[0], 400)
        self.assertNotIn(passwords["sender"].encode(), self.store.path.read_bytes())


if __name__ == "__main__":
    unittest.main()
