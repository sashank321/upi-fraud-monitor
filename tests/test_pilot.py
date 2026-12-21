from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app import Handler, pilot_url, serve
from autonomous_store import AutonomousStore
from demo_auth import DemoAuth, load_demo_passwords
from operations import backup_ledger, ledger_status
from payments import INDIA_TIME, RESUME_DELAY_SECONDS, PaymentError


class PilotTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "ledger.sqlite3"
        self.store = AutonomousStore(self.path, max_pending=1)

    def test_pause_and_resume_protect_new_debits_and_allow_idempotent_lookup(self):
        transfer, _ = self.store.transfer("canteen", 45000, "initial")
        _, token = self.store.claim_run()
        self.store.publish_turn(transfer, token, {
            "stage": "screen", "agent": "laya", "model": None, "audience": "Ledger",
            "decision": "reverse", "summary": "Demo reversal.",
        })
        self.store.change_controls("pause", "sender")
        self.assertEqual(self.store.transfer("canteen", 45000, "initial"), (transfer, False))
        with self.assertRaisesRegex(PaymentError, "Stop Switch"):
            self.store.transfer("canteen", 45000, "new")
        with self.assertRaisesRegex(PaymentError, "Stop Switch"):
            self.store.retry_reversed(transfer, "canteen", 45000, True, "sender")
        with self.assertRaisesRegex(PaymentError, "controls changed"):
            self.store.change_controls("resume", "sender", expected_revision=0)
        self.store.change_controls("resume", "sender", expected_revision=1)
        resume = self.store.controls()
        self.assertTrue(resume["paused"])
        self.assertGreater(resume["resume_at"], time.time() + RESUME_DELAY_SECONDS - 2)
        with patch("payments.time.time", return_value=resume["resume_at"]):
            self.assertFalse(self.store.controls()["paused"])
            self.assertTrue(self.store.transfer("canteen", 45000, "new")[1])
        self.assertTrue(ledger_status(self.path)["balanced"])

    def test_limits_count_pending_reservations_and_daily_totals(self):
        store = AutonomousStore(self.path)
        midnight = datetime(2026, 11, 25, tzinfo=INDIA_TIME).timestamp()
        store.change_controls("limits", "sender", expected_revision=0, limits={
            "per_payment": 70000, "daily": 100000, "recipients": {"canteen": 60000},
        })
        with patch("payments.time.time", return_value=midnight - 1):
            first, _ = store.transfer("canteen", 50000, "first")
            with self.assertRaisesRegex(PaymentError, "per-payment"):
                store.transfer("rent", 70001, "too-large")
            with self.assertRaisesRegex(PaymentError, "for this recipient"):
                store.transfer("canteen", 10001, "same-payee")
            with self.assertRaisesRegex(PaymentError, "daily outgoing"):
                store.transfer("rent", 50001, "daily-limit")
            store.cancel_pending(first, "sender")
            settled, _ = store.transfer("canteen", 60000, "settling")
            _, token = store.claim_run()
            store.publish_turn(settled, token, {"stage": "screen", "agent": "laya", "model": None,
                                                "audience": "Ledger", "decision": "clear", "summary": "Routine."})
            with self.assertRaisesRegex(PaymentError, "for this recipient"):
                store.transfer("canteen", 1, "over-limit")
        with patch("payments.time.time", return_value=midnight):
            self.assertTrue(store.transfer("canteen", 60000, "next-day")[1])
        self.assertTrue(ledger_status(self.path)["balanced"])

    def test_approved_hold_stays_cancellable_until_credit_posts(self):
        now = time.time()
        screen = {"stage": "screen", "agent": "laya", "model": None, "audience": "Panel",
                  "decision": "hold", "summary": "Unusual history.",
                  "assessment": {"risk_reasons": ["Amount exceeds the usual payment"]}}
        final = {"stage": "final", "agent": "laya", "model": None, "audience": "Ledger",
                 "decision": "settle", "summary": "Review supports release."}
        with patch("payments.time.time", return_value=now):
            transfer, _ = self.store.transfer("canteen", 45000, "scheduled")
            _, token = self.store.claim_run()
            self.assertTrue(self.store.publish_turn(transfer, token, screen))
            _, token = self.store.claim_run("deliberating")
        completed_at = now + 35
        with patch("payments.time.time", return_value=completed_at):
            self.assertTrue(self.store.publish_turn(transfer, token, final))
            state = self.store.dialogue(transfer)
            self.assertEqual(state["status"], "held")
            self.assertEqual(state["hold_reasons"], screen["assessment"]["risk_reasons"])
            self.assertEqual(state["release_after"], completed_at + self.store.held_release_seconds)
            self.assertIsNone(self.store.claim_run())
            self.assertEqual(self.store.receiver_receipt(transfer, "canteen")["credit_status"], "pending")
            self.store.expire()
            self.assertEqual(self.store.dialogue(transfer)["status"], "held")
        barrier = Barrier(2)

        def release():
            barrier.wait()
            self.store.expire()

        def cancel():
            barrier.wait()
            try:
                self.store.cancel_pending(transfer, "sender")
            except PaymentError as error:
                self.assertEqual(error.status, 409)

        with patch("payments.time.time", return_value=state["release_after"]), ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(action) for action in (release, cancel)]
            for task in tasks:
                task.result()
            self.store.expire()
            self.assertFalse(self.store.publish_turn(transfer, token, final))
        result = self.store.dialogue(transfer)
        credit = self.store.receiver_receipt(transfer, "canteen")["credit_status"]
        self.assertEqual(credit, "credited" if result["status"] == "settled" else "not_credited")
        self.assertIn(result["status"], ("settled", "cancelled"))
        self.assertEqual(ledger_status(self.path)["reserved_paise"], 0)
        self.assertTrue(ledger_status(self.path)["balanced"])

        with patch("payments.time.time", return_value=now + 70):
            completed, _ = self.store.transfer("rent", 45000, "scheduled-release")
            _, lease = self.store.claim_run()
            self.assertTrue(self.store.publish_turn(completed, lease, screen))
            _, lease = self.store.claim_run("deliberating")
            self.assertTrue(self.store.publish_turn(completed, lease, final))
            deadline = self.store.dialogue(completed)["release_after"]
        with patch("payments.time.time", return_value=deadline):
            self.store.expire()
            self.store.expire()
        self.assertEqual(self.store.receiver_receipt(completed, "rent")["credit_status"], "credited")
        self.assertEqual(self.store.view("receiver", "rent")["account"]["available"], 45000)

    def test_approval_too_close_to_deadline_returns_funds(self):
        screen = {"stage": "screen", "agent": "laya", "model": None, "audience": "Panel",
                  "decision": "hold", "summary": "Held for review."}
        final = {**screen, "stage": "final", "audience": "Ledger", "decision": "settle",
                 "summary": "Review supports release."}
        transfer, _ = self.store.transfer("canteen", 45000, "late-approval")
        _, lease = self.store.claim_run("screening")
        self.assertTrue(self.store.publish_turn(transfer, lease, screen))
        cutoff = self.store.dialogue(transfer)["expires_at"]
        with patch("payments.time.time", return_value=cutoff - self.store.held_release_seconds + 1):
            _, lease = self.store.claim_run("deliberating")
            self.assertTrue(self.store.publish_turn(transfer, lease, final))
        case = self.store.dialogue(transfer)
        self.assertEqual((case["status"], case["turns"][-1]["decision"]), ("cancelled", "reverse"))
        self.assertIn("finished too late", case["turns"][-1]["summary"])
        self.assertEqual(self.store.receiver_receipt(transfer, "canteen")["credit_status"], "not_credited")
        self.assertEqual(ledger_status(self.path)["reserved_paise"], 0)

    def test_late_report_stops_model_clear_or_scheduled_credit(self):
        for queued_review in (False, True):
            with self.subTest(queued_review=queued_review):
                store = AutonomousStore(self.path.with_name(f"late-{queued_review}.sqlite3"))
                payment, _ = store.transfer("canteen", 45000, "original")
                _, lease = store.claim_run("screening")
                turn = {"stage": "screen", "agent": "laya", "model": None, "audience": "Ledger",
                        "decision": "hold" if queued_review else "clear", "summary": "Test result."}
                if queued_review:
                    self.assertTrue(store.publish_turn(payment, lease, turn))
                    _, lease = store.claim_run("deliberating")
                    self.assertTrue(store.publish_turn(payment, lease, {**turn, "stage": "final", "decision": "settle"}))
                reported, _ = store.transfer("canteen", 1000, "warning", safety_signals=["pay_to_receive"])
                self.assertEqual(store.dialogue(reported)["status"], "cancelled")
                self.assertEqual(store.dialogue(payment)["status"], "cancelled")
                if queued_review:
                    with patch("autonomous_store.time.time", return_value=time.time() + store.held_release_seconds + 1):
                        store.expire()
                else:
                    self.assertFalse(store.publish_turn(payment, lease, turn))
                result = store.dialogue(payment)
                self.assertEqual(result["status"], "cancelled")
                self.assertTrue(result["safety_review"])
                self.assertEqual(result["turns"][-1]["decision"], "reverse")
                self.assertEqual(store.receiver_receipt(payment, "canteen")["credit_status"], "not_credited")
                self.assertTrue(ledger_status(store.path)["balanced"])

    def test_report_works_with_full_queue_paused_debits_and_no_available_balance(self):
        reference, _ = self.store.transfer("canteen", 10000000, "all")
        _, lease = self.store.claim_run("screening")
        self.store.change_controls("pause", "sender")
        with ThreadPoolExecutor(max_workers=3) as workers:
            results = list(workers.map(lambda _: self.store.report_concern("canteen", ["remote_access"], "one"),
                                       range(3)))
        self.assertEqual(results, [results[0]] * 3)
        self.assertEqual(results[0]["stopped"], 1)
        self.assertFalse(self.store.publish_turn(reference, lease, {"stage": "screen", "decision": "clear"}))
        self.assertEqual(self.store.queue_status()["pending"], 0)
        self.assertEqual(self.store.view("sender")["account"]["available"], 10000000)
        self.assertEqual(self.store.receiver_receipt(reference, "canteen")["credit_status"], "not_credited")
        self.assertTrue(ledger_status(self.path)["balanced"])

    def test_report_only_stops_matching_uncredited_payments_and_expires_once(self):
        store = AutonomousStore(self.path)
        posted, _ = store.transfer("canteen", 1000, "posted")
        pending = [store.transfer("canteen", 45000, f"pending-{i}")[0] for i in range(2)]
        unrelated, _ = store.transfer("rent", 45000, "unrelated")
        report = store.report_concern("canteen", ["pay_to_receive"], "report")
        self.assertEqual(report["stopped"], 2)
        self.assertEqual(store.receiver_receipt(posted, "canteen")["credit_status"], "credited")
        self.assertEqual(store.receiver_receipt(unrelated, "rent")["credit_status"], "pending")
        for reference in pending:
            self.assertTrue(store.dialogue(reference)["safety_review"])
            with self.assertRaises(PaymentError):
                store.retry_reversed(reference, "canteen", 45000, True, "sender")
        for amount in (5000, 25000, 4500000):
            ref, _ = store.transfer("canteen", amount, str(amount))
            self.assertEqual(store.dialogue(ref)["status"], "cancelled")
        store.cancel_pending(unrelated, "sender")
        with patch("payments.time.time", return_value=report["until"] + 1):
            self.assertEqual(store.report_concern("canteen", ["pay_to_receive"], "report"), report)
            self.assertEqual(store.controls()["safety_stops"], {})
            fresh, _ = store.transfer("canteen", 45000, "new")
            self.assertEqual(store.dialogue(fresh)["status"], "screening")
        self.assertTrue(ledger_status(self.path)["balanced"])

    def test_concurrent_admission_does_not_reserve_excess_funds(self):
        barrier = Barrier(4)

        def submit(index):
            barrier.wait()
            try:
                return self.store.transfer("canteen", 45000, f"payment-{index}")[0]
            except PaymentError as error:
                self.assertEqual(error.status, 503)
                return None

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(submit, range(4)))
        admitted = [index for index, result in enumerate(results) if result is not None]
        self.assertEqual(len(admitted), 1)
        index = admitted[0]
        self.assertEqual(self.store.transfer("canteen", 45000, f"payment-{index}"), (results[index], False))
        self.assertEqual(ledger_status(self.path)["reserved_paise"], 45000)
        with self.store.transaction() as db:
            db.execute("UPDATE transfers SET expires_at = ?", (time.time() - 1,))
        self.store.expire()
        self.assertEqual(self.store.queue_status()["pending"], 0)
        self.assertTrue(self.store.transfer("canteen", 45000, "next")[1])
        self.assertTrue(ledger_status(self.path)["balanced"])

    def test_reservation_failure_rolls_back_and_request_can_be_retried(self):
        original_post = self.store.post

        def fail_after_post(*arguments):
            original_post(*arguments)
            raise sqlite3.OperationalError("Injected failure after writing the reservation")

        with patch.object(self.store, "post", side_effect=fail_after_post):
            with self.assertRaises(sqlite3.OperationalError):
                self.store.transfer("canteen", 45000, "failed-write")
        self.assertFalse(self.store.view("sender")["transfers"])
        self.assertEqual(ledger_status(self.path)["reserved_paise"], 0)
        _, created = self.store.transfer("canteen", 45000, "failed-write")
        self.assertTrue(created)
        self.assertEqual(ledger_status(self.path)["reserved_paise"], 45000)

    def test_reconciliation_rejects_credit_to_the_wrong_recipient(self):
        transfer, _ = self.store.transfer("canteen", 45000, "credit")
        _, token = self.store.claim_run()
        self.store.publish_turn(transfer, token, {"stage": "screen", "agent": "laya", "model": None,
                                                  "audience": "Ledger", "decision": "clear", "summary": "Routine."})
        self.assertTrue(ledger_status(self.path, integrity_check=True)["balanced"])
        self.assertEqual(self.store.receiver_receipt(transfer, "canteen")["credit_status"], "credited")

        with self.store.transaction() as db:
            db.execute("""UPDATE journal SET account_id = 'rent'
                          WHERE transfer_id = ? AND operation = 'settled' AND line = 1""", (transfer,))
            db.execute("UPDATE accounts SET available = 0 WHERE id = 'canteen'")
            db.execute("UPDATE accounts SET available = 45000 WHERE id = 'rent'")
        result = ledger_status(self.path, integrity_check=True)
        self.assertEqual((result["account_mismatches"], result["invalid_journal_pairs"]), (0, 0))
        self.assertTrue(result["integrity_ok"])
        self.assertEqual(result["posting_mismatches"], 1)
        self.assertFalse(result["balanced"])
        self.assertEqual(self.store.receiver_receipt(transfer, "canteen")["credit_status"], "unverified")
        with self.assertRaisesRegex(ValueError, "failed verification"):
            backup_ledger(self.path, self.path.with_name("rejected.sqlite3"))
        with self.assertRaisesRegex(RuntimeError, "Pilot ledger verification failed"):
            serve(self.path, 0, "127.0.0.1", None, False, "https://localhost", self.path.with_suffix(".json"), mode="pilot")

    def test_payment_state_journal_and_agent_turns_use_one_read_snapshot(self):
        transfer, _ = self.store.transfer("canteen", 45000, "snapshot")
        _, token = self.store.claim_run()
        serialize = self.store.serialize

        def settle_after_read(row):
            self.store.publish_turn(transfer, token, {"stage": "screen", "agent": "laya", "model": None,
                                                     "audience": "Ledger", "decision": "clear", "summary": "Routine."})
            return serialize(row)

        with patch.object(self.store, "serialize", side_effect=settle_after_read):
            earlier = self.store.dialogue(transfer)
        later = self.store.dialogue(transfer)
        self.assertEqual((earlier["status"], earlier["turns"]), ("screening", []))
        self.assertEqual(len(earlier["journal"]), 2)
        self.assertEqual(later["status"], "settled")
        self.assertEqual(len(later["turns"]), 1)
        self.assertEqual(len(later["journal"]), 4)

    def test_request_payload_requires_the_declared_json_bytes(self):
        headers = Message()
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = "3"
        handler = SimpleNamespace(headers=headers, rfile=BytesIO(b"{}"))
        with self.assertRaises(PaymentError):
            Handler.read_payload(handler)
        headers.replace_header("Content-Length", "2")
        handler.rfile = BytesIO(b"{}")
        self.assertEqual(Handler.read_payload(handler), {})

    def test_daily_limit_is_enforced_when_requests_arrive_together(self):
        store = AutonomousStore(self.path)
        store.change_controls("limits", "sender", expected_revision=0, limits={
            "per_payment": None, "daily": 80000, "recipients": {},
        })
        barrier = Barrier(2)

        def submit(index):
            barrier.wait()
            try:
                store.transfer("canteen", 45000, f"spend-{index}")
                return 201
            except PaymentError as error:
                return error.status

        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(sorted(executor.map(submit, range(2))), [201, 409])
        audit = ledger_status(self.path)
        self.assertEqual(audit["reserved_paise"], 45000)
        self.assertTrue(audit["balanced"])

    def test_active_backup_restores_ledger_without_sessions(self):
        signins = self.path.with_suffix(".json")
        auth = DemoAuth(self.store, signins)
        passwords = load_demo_passwords(signins)
        token, _ = auth.sign_in("bank", passwords["bank"], None)
        transfer, _ = self.store.transfer("canteen", 45000, "payment")
        backup = self.path.with_name("backup.sqlite3")
        result = backup_ledger(self.path, backup)
        self.assertTrue(result["balanced"])
        self.assertTrue(result["integrity_ok"])
        restored = AutonomousStore(backup)
        self.assertEqual(restored.dialogue(transfer)["status"], "screening")
        self.assertEqual(restored.queue_status()["pending"], 1)
        self.assertIsNone(DemoAuth(restored, signins).session(auth.cookie(token)))
        self.assertIsNotNone(auth.session(auth.cookie(token)))
        with self.assertRaises(FileExistsError):
            backup_ledger(self.path, backup)
        with self.store.transaction() as db:
            db.execute("UPDATE accounts SET available = available + 1 WHERE id = 'canteen'")
        self.assertFalse(ledger_status(self.path)["balanced"])
        rejected = self.path.with_name("invalid.sqlite3")
        with self.assertRaises(ValueError):
            backup_ledger(self.path, rejected)
        self.assertFalse(rejected.exists())

    def test_https_origin_secure_sessions_and_pilot_permissions(self):
        origin = pilot_url("https://pilot.example:8443/")
        for malformed in ("http://pilot.example", "https://user@pilot.example", "https://pilot.example/bank"):
            with self.assertRaises(ValueError):
                pilot_url(malformed)
        signins = self.path.with_suffix(".json")
        with self.assertRaises(ValueError):
            DemoAuth(self.store, signins, pilot=True)
        passwords = load_demo_passwords(signins)
        auth = DemoAuth(self.store, signins, pilot=True)
        engine = Mock()
        engine.ready.return_value = True
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(
            Handler, store=self.store, auth=auth, model=None, public_url=origin, openbot_url=None,
            decision_engine=engine,
        ))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever, daemon=True).start()

        def request(path, body=None, cookie="", **headers):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                connection.request("POST" if body is not None else "GET", path,
                                   json.dumps(body) if body is not None else None,
                                   {"Host": "pilot.example:8443", "Origin": origin, "Cookie": cookie,
                                    "Content-Type": "application/json", **headers})
                response = connection.getresponse()
                return response.status, json.loads(response.read()), dict(response.getheaders())
            finally:
                connection.close()

        login = {"username": "bank", "password": passwords["bank"], "remember": True}
        self.assertEqual(request("/api/login", login, Origin="http://pilot.example:8443")[0], 403)
        self.assertEqual(request("/api/login", login, Host="other.example")[0], 403)
        status, result, headers = request("/api/login", login)
        self.assertEqual(status, 200)
        self.assertFalse(result["user"]["can_switch"])
        self.assertIn("Secure", headers["Set-Cookie"])
        self.assertNotIn("Max-Age", headers["Set-Cookie"])
        cookie = headers["Set-Cookie"].split(";")[0]
        self.assertTrue(cookie.startswith("__Host-upi_pilot_session="))
        self.assertEqual(request("/api/session/switch", {"username": "sender"}, cookie)[0], 403)
        self.assertEqual(request("/api/bank/reset-sender-balance", {}, cookie)[0], 403)
        self.assertNotIn("sender_balance_reset", request("/api/bank", cookie=cookie)[1])
        self.assertEqual(request("/api/bank/shadow")[0], 401)
        self.assertEqual(request("/api/bank/shadow", cookie=cookie)[1]["scored"], 0)
        self.assertEqual(request("/api/bank/operations")[0], 401)
        self.assertTrue(request("/api/bank/operations", cookie=cookie)[1]["ledger"]["balanced"])
        sender = request("/api/login", {"username": "sender", "password": passwords["sender"]})[2]["Set-Cookie"].split(";")[0]
        self.assertFalse(request("/api/sender", cookie=sender)[1]["retries_enabled"])
        self.assertEqual(request("/api/bank/operations", cookie=sender)[0], 403)
        self.assertEqual(request("/api/bank/shadow", cookie=sender)[0], 403)
        self.assertEqual(request("/api/transfers/" + "a" * 32 + "/retry", {}, sender)[0], 403)
        self.assertEqual(request("/readyz")[0], 200)
        engine.ready.return_value = False
        self.assertEqual(request("/readyz")[0], 503)
        self.assertEqual(request("/health")[0], 200)
        engine.ready.return_value = True
        transfer, _ = self.store.transfer("canteen", 45000, "queue-filler")
        self.assertEqual(request("/readyz")[0], 503)
        controls = "/api/sender/controls"
        self.assertEqual(request(controls, {"action": "pause"}, cookie)[0], 403)
        self.assertTrue(request(controls, {"action": "pause"}, sender)[1]["paused"])
        resume = {"action": "resume", "revision": 1}
        self.assertEqual(request(controls, resume, sender)[0], 401)
        self.assertTrue(request(controls, {**resume, "password": passwords["sender"]}, sender)[1]["paused"])
        cancel = f"/api/transfers/{transfer}/cancel"
        self.assertEqual(request(cancel, {}, cookie)[0], 403)
        self.assertEqual(request(cancel, {}, sender)[0], 200)
        self.assertEqual(request(cancel, {}, sender)[0], 200)
        self.assertEqual(self.store.receiver_receipt(transfer, "canteen")["credit_status"], "not_credited")
        self.assertTrue(ledger_status(self.path)["balanced"])
