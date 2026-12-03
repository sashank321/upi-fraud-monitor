"""Transactional queue and ledger writes for autonomous simulated payments."""

import json
import time
from uuid import uuid4

from payments import ORCHESTRATION_POLICY, PAYER, SENDER_RETRY_POLICY, PaymentError, Store, safety_reasons


PAYMENT_SECONDS = 240
RUN_LEASE_SECONDS = 150
HELD_RELEASE_SECONDS = 20
MODEL_SCREEN_MIN_PAISE = 25000
SMALL_PAYMENT_WINDOW_SECONDS = 600
SMALL_PAYMENT_WINDOW_PAISE = 250000


class AutonomousStore(Store):
    autonomous = True

    def __init__(self, path, *, max_pending=8, held_release_seconds=HELD_RELEASE_SECONDS,
                 model_screen_min_paise=MODEL_SCREEN_MIN_PAISE):
        if type(max_pending) is not int or max_pending < 1:
            raise ValueError("Payment queue capacity must be a positive integer.")
        self.max_pending = max_pending
        self.held_release_seconds = held_release_seconds
        self.model_screen_min_paise = model_screen_min_paise
        super().__init__(path)

    def queue_status(self):
        with self.connection() as db:
            row = db.execute("SELECT COUNT(*) AS pending, MIN(created_at) AS oldest FROM transfers WHERE status = 'held'").fetchone()
        return {"pending": row["pending"], "capacity": self.max_pending,
                "oldest_seconds": max(0, int(time.time() - row["oldest"])) if row["oldest"] is not None else 0}

    def retry_reversed(self, original_id, payee, amount, confirmed, actor):
        if confirmed is not True or not isinstance(payee, str) or type(amount) is not int:
            raise PaymentError("Confirm the amount and recipient to retry this payment.")
        with self.transaction() as db:
            original = db.execute("""SELECT payee, amount, status, evidence, cancelled_by
                                     FROM transfers WHERE id = ? AND payer = ?""",
                                  (original_id, PAYER)).fetchone()
            if original is None:
                raise PaymentError("Payment not found.", 404)
            if original["status"] != "cancelled":
                raise PaymentError("Only reversed payments can be retried this way.", 409)
            if original["cancelled_by"]:
                raise PaymentError("Submit a new payment for screening after a sender cancellation.", 409)
            if (original["payee"], original["amount"]) != (payee, amount):
                raise PaymentError("Confirm the original amount and recipient.", 409)
            existing = db.execute("SELECT retry_id FROM transfer_retries WHERE original_id = ?", (original_id,)).fetchone()
            if existing:
                return existing["retry_id"], False
            now = time.time()
            self.check_debit_controls(db, payee, amount, now)
            if safety_reasons(json.loads(original["evidence"])) or self.has_recent_safety_report(db, payee, now):
                raise PaymentError("Payment safety review prevents a confirmed retry to this recipient.", 409)
            if amount < self.model_screen_min_paise:
                self.check_small_payment_budget(db, amount, now)
            if db.execute("SELECT available FROM accounts WHERE id = ?", (PAYER,)).fetchone()[0] < amount:
                raise PaymentError("Insufficient available demo balance.", 409)

            retry_id = uuid4().hex
            evidence = self.collect_evidence(db, payee, amount, now, legacy_signals=False)
            note = "The sender confirmed the original amount and recipient. A new payment settled without another model review."
            db.execute(
                """INSERT INTO transfers(id, payer, payee, amount, request_key, status, created_at,
                                         resolved_at, policy_version, evidence, review_note)
                   VALUES (?, ?, ?, ?, ?, 'settled', ?, ?, ?, ?, ?)""",
                (retry_id, PAYER, payee, amount, retry_id, now, now, SENDER_RETRY_POLICY, json.dumps(evidence), note),
            )
            db.execute("INSERT INTO transfer_retries(original_id, retry_id, confirmed_by) VALUES (?, ?, ?)",
                       (original_id, retry_id, actor))
            self.post(db, retry_id, "confirmed_retry", (PAYER, "available"), (payee, "available"), amount)
            db.execute("INSERT INTO payment_runs(transfer_id, phase) VALUES (?, 'completed')", (retry_id,))
            self.insert_turn(db, retry_id, {"stage": "final", "agent": "sender", "model": None,
                                           "audience": "Ledger", "decision": "settle", "summary": note}, now)
            return retry_id, True

    def cancel_pending(self, transfer_id, actor):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM transfers WHERE id = ? AND payer = ?", (transfer_id, PAYER)).fetchone()
            if row is None:
                raise PaymentError("Payment not found.", 404)
            if row["cancelled_by"]:
                return
            now = time.time()
            if row["status"] != "held" or row["expires_at"] <= now:
                raise PaymentError("This payment is no longer available to cancel. Check its latest status.", 409)
            summary = "The sender cancelled the payment. The reservation was returned before credit posted."
            db.execute("UPDATE transfers SET cancelled_by = ? WHERE id = ?", (actor, transfer_id))
            if row["policy_version"] == ORCHESTRATION_POLICY:
                self.insert_turn(db, transfer_id, {"stage": "final", "agent": "sender", "model": None,
                                                   "audience": "Ledger", "decision": "reverse", "summary": summary}, now)
                self.finish_run(db, row, "cancelled", now, summary)
            else:
                self.finish(db, row, "cancelled", now, summary)

    def check_small_payment_budget(self, db, amount, now):
        spent = db.execute("""SELECT COALESCE(SUM(amount), 0) FROM transfers
                             WHERE payer = ? AND amount < ? AND created_at > ? AND created_at <= ?
                               AND status IN ('held', 'settled')""",
                           (PAYER, self.model_screen_min_paise, now - SMALL_PAYMENT_WINDOW_SECONDS, now)).fetchone()[0]
        if spent + amount > SMALL_PAYMENT_WINDOW_PAISE:
            raise PaymentError("The recent small-payment limit was reached. Try again after earlier payments leave the limit window.", 409)

    def queue_transfer(self, db, payee, amount, request_key, now, *, safety_signals=()):
        direct = amount < self.model_screen_min_paise
        if not direct:
            pending = db.execute("SELECT COUNT(*) FROM transfers WHERE status = 'held'").fetchone()[0]
            if pending >= self.max_pending:
                raise PaymentError("Payment screening is busy. Try again shortly.", 503)
        transfer_id = uuid4().hex
        evidence = self.collect_evidence(db, payee, amount, now, legacy_signals=False, safety_signals=safety_signals)
        reasons = safety_reasons(evidence) if direct else []
        if direct and not reasons:
            self.check_small_payment_budget(db, amount, now)
        db.execute(
            """INSERT INTO transfers(id, payer, payee, amount, request_key, status, created_at,
                       expires_at, policy_version, evidence)
               VALUES (?, ?, ?, ?, ?, 'held', ?, ?, ?, ?)""",
            (transfer_id, PAYER, payee, amount, request_key, now, None if direct else now + PAYMENT_SECONDS,
             ORCHESTRATION_POLICY, json.dumps(evidence)),
        )
        self.post(db, transfer_id, "reserve", (PAYER, "available"), (PAYER, "reserved"), amount)
        db.execute("INSERT INTO payment_runs(transfer_id, phase) VALUES (?, 'screening')", (transfer_id,))
        if direct:
            decision = "reverse" if reasons else "clear"
            summary = ("The sender’s safety report prevented credit. The reservation was returned. " + " ".join(reasons)
                       if reasons else "The low-value payment passed admission controls and posted without model screening.")
            self.insert_turn(db, transfer_id, {"stage": "screen", "agent": "system", "model": None, "audience": "Ledger",
                                             "decision": decision, "summary": summary,
                                             "assessment": {"model_skipped": True, "risk_reasons": reasons}}, now)
            self.finish_run(db, {"id": transfer_id, "payer": PAYER, "payee": payee, "amount": amount},
                            "cancelled" if reasons else "settled", now, summary)
        return transfer_id

    def claim_run(self, phase=None):
        with self.transaction() as db:
            now = time.time()
            row = db.execute(
                """SELECT r.transfer_id FROM payment_runs AS r JOIN transfers AS t ON t.id = r.transfer_id
                   WHERE r.phase IN ('screening', 'deliberating') AND (r.leased_until IS NULL OR r.leased_until <= ?)
                     AND (? IS NULL OR r.phase = ?)
                     AND r.release_after IS NULL AND t.status = 'held' AND t.expires_at > ?
                   ORDER BY t.created_at, t.id LIMIT 1""", (now, phase, phase, now),
            ).fetchone()
            if row is None:
                return None
            transfer_id = row["transfer_id"]
            token = uuid4().hex
            db.execute("UPDATE payment_runs SET lease_token = ?, leased_until = ? WHERE transfer_id = ?",
                       (token, now + RUN_LEASE_SECONDS, transfer_id))
            return transfer_id, token

    def dialogue(self, transfer_id):
        return self.investigation_case(transfer_id, include_journal=True, include_turns=True)

    @staticmethod
    def insert_turn(db, transfer_id, turn, now):
        db.execute(
            """INSERT INTO payment_turns(transfer_id, stage, agent, model, audience, decision, summary, created_at, assessment)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (transfer_id, turn["stage"], turn["agent"], turn["model"], turn["audience"],
             turn["decision"], turn["summary"], now, json.dumps(turn.get("assessment", {}))),
        )

    def credit_safety_reasons(self, db, row, evidence, now):
        reasons = safety_reasons(evidence)
        if not reasons and self.has_recent_safety_report(db, row["payee"], now):
            evidence["recent_safety_report"] = True
            db.execute("UPDATE transfers SET evidence = ? WHERE id = ?", (json.dumps(evidence), row["id"]))
            return safety_reasons(evidence)
        return reasons

    def publish_turn(self, transfer_id, token, turn):
        with self.transaction() as db:
            now = time.time()
            row = db.execute(
                """SELECT t.*, r.phase FROM transfers AS t JOIN payment_runs AS r ON r.transfer_id = t.id
                   WHERE t.id = ? AND t.status = 'held' AND t.expires_at > ?
                     AND r.lease_token = ? AND r.leased_until > ?""", (transfer_id, now, token, now),
            ).fetchone()
            if not row:
                return False
            stage, decision = turn["stage"], turn["decision"]
            if stage == "screen" and row["phase"] != "screening":
                return False
            if stage in {"review", "final"} and row["phase"] != "deliberating":
                return False
            evidence = json.loads(row["evidence"]) if stage in {"screen", "final"} else None
            if evidence and decision in {"clear", "settle"}:
                reasons = self.credit_safety_reasons(db, row, evidence, now)
                if reasons:
                    decision = "reverse"
                    turn = {**turn, "decision": decision, "summary": turn["summary"] +
                            " Payment safety policy returned the reservation. " + " ".join(reasons),
                            "assessment": {**turn.get("assessment", {}), "settlement_safety_reasons": reasons}}
            release_after = None
            if stage == "final" and decision == "settle" and self.held_release_seconds:
                release_after = now + self.held_release_seconds
                if release_after >= row["expires_at"]:
                    decision = "reverse"
                    turn = {**turn, "decision": decision, "summary": turn["summary"] +
                            " The review finished too late for the sender cancellation window. The reservation was returned."}
                    release_after = None
            self.insert_turn(db, transfer_id, turn, now)
            if stage == "screen":
                evidence["reasons"] = [turn["summary"]] if decision == "hold" else []
                evidence["hold_reasons"] = turn.get("assessment", {}).get("risk_reasons", []) if decision == "hold" else []
                db.execute("UPDATE transfers SET evidence = ? WHERE id = ?", (json.dumps(evidence), transfer_id))
                if decision == "hold":
                    db.execute(
                        """UPDATE payment_runs SET phase = 'deliberating', considered_hold = 1,
                               lease_token = NULL, leased_until = NULL WHERE transfer_id = ?""",
                        (transfer_id,),
                    )
                else:
                    self.finish_run(db, row, "settled" if decision == "clear" else "cancelled", now, turn["summary"])
            elif stage == "final":
                if release_after is not None:
                    db.execute("""UPDATE payment_runs SET release_after = ?, lease_token = NULL, leased_until = NULL
                                  WHERE transfer_id = ?""", (release_after, transfer_id))
                    return True
                self.finish_run(db, row, "settled" if decision == "settle" else "cancelled", now, turn["summary"])
            return True

    def finish_run(self, db, row, status, now, summary):
        self.finish(db, row, status, now, summary)
        db.execute(
            "UPDATE payment_runs SET phase = ?, lease_token = NULL, leased_until = NULL, release_after = NULL WHERE transfer_id = ?",
            ("completed" if status == "settled" else "reversed", row["id"]),
        )

    def expire(self):
        with self.transaction() as db:
            now = time.time()
            for row in db.execute(
                """SELECT t.*, p.summary AS release_summary FROM transfers t
                   JOIN payment_runs r ON r.transfer_id = t.id
                   JOIN payment_turns p ON p.transfer_id = t.id AND p.stage = 'final' AND p.decision = 'settle'
                   WHERE t.status = 'held' AND t.expires_at > ? AND r.phase = 'deliberating'
                     AND r.release_after <= ?""", (now, now),
            ).fetchall():
                reasons = self.credit_safety_reasons(db, row, json.loads(row["evidence"]), now)
                if reasons:
                    summary = "Payment safety policy returned the reservation before credit. " + " ".join(reasons)
                    self.insert_turn(db, row["id"], {"stage": "final", "agent": "system", "model": None,
                                                   "audience": "Ledger", "decision": "reverse", "summary": summary,
                                                   "assessment": {"settlement_safety_reasons": reasons}}, now)
                    self.finish_run(db, row, "cancelled", now, summary)
                else:
                    self.finish_run(db, row, "settled", now, row["release_summary"])
            for row in db.execute(
                "SELECT * FROM transfers WHERE status = 'held' AND expires_at <= ? LIMIT 50", (now,),
            ).fetchall():
                if row["policy_version"] == ORCHESTRATION_POLICY:
                    summary = "The decision deadline expired. The reservation was returned to the sender."
                    self.insert_turn(db, row["id"], {"stage": "final", "agent": "system", "model": None,
                                                   "audience": "Ledger", "decision": "reverse", "summary": summary}, now)
                    self.finish_run(db, row, "expired", now, summary)
                else:
                    self.finish(db, row, "expired", now, "Verification window expired.")

    def resolve(self, transfer_id, action, note, verified):
        raise PaymentError("This workspace settles and reverses payments automatically.", 409)
