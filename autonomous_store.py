"""Transactional queue and ledger writes for autonomous simulated payments."""

import json
import time
from uuid import uuid4

import payer_checks
import qr_safety
import shop_helpers
from laya_decisions import context_concerns, SCREENING_POLICY, incoming_burst, screening_context
from payments import (CONTEXT_SCENARIOS, ORCHESTRATION_POLICY, PAYER, SAFETY_REPORT_SECONDS,
                      PaymentError, Store, safety_reasons, validate_signals)


PAYMENT_SECONDS = 240
RUN_LEASE_SECONDS = 150
HELD_RELEASE_SECONDS = 20
MODEL_SCREEN_MIN_PAISE = 25000
SMALL_PAYMENT_WINDOW_SECONDS = 600
COOLING_SECONDS = 60  # Stands for an hour or more in a real service.
SMALL_PAYMENT_WINDOW_PAISE = 250000


class AutonomousStore(Store):
    autonomous = True

    def __init__(self, path, *, max_pending=8, held_release_seconds=HELD_RELEASE_SECONDS, cooling_seconds=None,
                 model_screen_min_paise=MODEL_SCREEN_MIN_PAISE):
        if type(max_pending) is not int or max_pending < 1:
            raise ValueError("Payment queue capacity must be a positive integer.")
        self.max_pending = max_pending
        self.held_release_seconds = held_release_seconds
        self.cooling_seconds = COOLING_SECONDS if cooling_seconds is None and held_release_seconds else cooling_seconds or 0
        self.model_screen_min_paise = model_screen_min_paise
        super().__init__(path)
        with self.transaction() as db:
            qr_safety.install(db)
            shop_helpers.install(db)

    def queue_status(self):
        with self.connection() as db:
            row = db.execute("SELECT COUNT(*) AS pending, MIN(created_at) AS oldest FROM transfers WHERE status = 'held'").fetchone()
        return {"pending": row["pending"], "capacity": self.max_pending,
                "oldest_seconds": max(0, int(time.time() - row["oldest"])) if row["oldest"] is not None else 0}

    def report_concern(self, payee, signals, key):
        """Record a warning and stop uncredited transfers in the same ledger transaction."""
        signals = validate_signals(signals)
        if not signals or not isinstance(payee, str) or payee == PAYER:
            raise PaymentError("Choose a recipient and a safety concern.")
        if not isinstance(key, str) or not 1 <= len(key.strip()) <= 100:
            raise PaymentError("A valid Idempotency-Key is required.")
        with self.transaction() as db:
            previous = db.execute("SELECT * FROM safety_reports WHERE payer = ? AND request_key = ?",
                                  (PAYER, key)).fetchone()
            if previous:
                if previous["payee"] != payee or json.loads(previous["signals"]) != signals:
                    raise PaymentError("This request key belongs to another report.", 409)
                return {"stopped": previous["stopped"], "until": previous["created_at"] + SAFETY_REPORT_SECONDS}
            if not db.execute("SELECT 1 FROM accounts WHERE id = ?", (payee,)).fetchone():
                raise PaymentError("Recipient does not exist.", 404)
            now = time.time()
            stopped = self.stop_pending(db, payee, now)
            db.execute("""INSERT INTO safety_reports(payer, payee, request_key, signals, created_at, stopped)
                          VALUES (?, ?, ?, ?, ?, ?)""", (PAYER, payee, key, json.dumps(signals), now, stopped))
            return {"stopped": stopped, "until": now + SAFETY_REPORT_SECONDS}

    def stop_pending(self, db, payee, now):
        pending = db.execute("SELECT * FROM transfers WHERE payer = ? AND payee = ? AND status = 'held'",
                             (PAYER, payee)).fetchall()
        for row in pending:
            evidence = json.loads(row["evidence"])
            evidence["recent_safety_report"] = True
            db.execute("UPDATE transfers SET evidence = ? WHERE id = ?", (json.dumps(evidence), row["id"]))
            summary = "The sender reported a safety concern before credit. The reservation was returned."
            if row["policy_version"] == ORCHESTRATION_POLICY:
                self.insert_turn(db, row["id"], {"stage": "final", "agent": "system", "model": None,
                                "audience": "Ledger", "decision": "reverse", "summary": summary,
                                "assessment": {"settlement_safety_reasons": safety_reasons(evidence)}}, now)
                self.finish_run(db, row, "cancelled", now, summary)
            else:
                self.finish(db, row, "cancelled", now, summary)
        return len(pending)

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
            if db.execute("SELECT available FROM accounts WHERE id = ?", (PAYER,)).fetchone()[0] < amount:
                raise PaymentError("Insufficient available demo balance.", 409)

            retry_id = self.queue_transfer(db, payee, amount, uuid4().hex, now, retry=True,
                                           scenario=json.loads(original["evidence"]).get("scenario", "usual"),
                                           sender_check=json.loads(original["evidence"]).get("sender_check"))
            db.execute("INSERT INTO transfer_retries(original_id, retry_id, confirmed_by) VALUES (?, ?, ?)",
                       (original_id, retry_id, actor))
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

    @staticmethod
    def comparable_windows(db, payee, now):
        """Seven indexed half-hour lookups. Return counts only, never payer identifiers."""
        query = """SELECT COUNT(*) FROM (
                       SELECT payer FROM prior_payments WHERE payee = ?1 AND settled_at BETWEEN ?2 AND ?3
                       UNION
                       SELECT payer FROM transfers WHERE payee = ?1 AND status = 'settled'
                         AND resolved_at BETWEEN ?2 AND ?3
                   )"""
        ends = (now - day * 86400 for day in range(1, 8))
        return [db.execute(query, (payee, end - 1800, end)).fetchone()[0] for end in ends]

    def queue_transfer(self, db, payee, amount, request_key, now, *, safety_signals=(), retry=False, scenario="usual", scan=None,
                       answers=None, device_confirmed=False, sender_check=None):
        small = amount < self.model_screen_min_paise
        evidence = self.collect_evidence(db, payee, amount, now, legacy_signals=False, safety_signals=safety_signals)
        context = {name: dict(facts) for name, facts in CONTEXT_SCENARIOS[scenario].items()}
        swapped = qr_safety.swap_shops(db, payee, now)
        if swapped:
            context["recipient_account"]["shops_confirming_swapped_qr"] = swapped
        evidence.update(scenario=scenario, context=context)
        if scan is not None:
            evidence["qr"] = qr_safety.use_scan(db, scan, payee, now)
        if sender_check:
            evidence["sender_check"] = sender_check
        reasons = safety_reasons(evidence)
        if not reasons:
            payer_checks.confirm(db, evidence, amount, now, answers, device_confirmed)
        concerns = context_concerns(evidence)
        if small and not reasons:
            self.check_small_payment_budget(db, amount, now)
            # Use the same evidence snapshot as the worker. A flagged small
            # transfer must never fall back to direct credit when the queue fills.
            evidence["hold_reasons"] = screening_context({**evidence, "amount": amount})[2]
        direct = bool(reasons) or (small and not retry and not evidence.get("hold_reasons") and not concerns)
        if not direct:
            # A payment waiting out its cooling-off time needs no worker, so it must not block others.
            pending = db.execute("""SELECT COUNT(*) FROM transfers t LEFT JOIN payment_runs r ON r.transfer_id = t.id
                                    WHERE t.status = 'held' AND r.release_after IS NULL""").fetchone()[0]
            if pending >= self.max_pending:
                raise PaymentError("Payment screening is busy. Try again shortly.", 503)
            if incoming_burst(evidence):
                evidence["recipient_activity"]["same_half_hour_previous_7_days"] = self.comparable_windows(db, payee, now)
        if safety_signals:
            self.stop_pending(db, payee, now)
        transfer_id = uuid4().hex
        db.execute(
            """INSERT INTO transfers(id, payer, payee, amount, request_key, status, created_at,
                       expires_at, policy_version, evidence)
               VALUES (?, ?, ?, ?, ?, 'held', ?, ?, ?, ?)""",
            (transfer_id, PAYER, payee, amount, request_key, now, None if direct else now + PAYMENT_SECONDS,
             ORCHESTRATION_POLICY, json.dumps(evidence)),
        )
        self.post(db, transfer_id, "reserve", (PAYER, "available"), (PAYER, "reserved"), amount)
        db.execute("INSERT INTO payment_runs(transfer_id, phase) VALUES (?, 'screening')", (transfer_id,))
        if scan is not None:
            db.execute("UPDATE qr_scans SET transfer_id = ? WHERE id = ?", (transfer_id, scan))
        if direct:
            decision = "reverse" if reasons else "clear"
            summary = ("The sender’s safety report prevented credit. The reservation was returned. " + " ".join(reasons)
                       if reasons else "The low-value payment passed spending and activity checks and posted without model screening.")
            self.insert_turn(db, transfer_id, {"stage": "screen", "agent": "system", "model": None, "audience": "Ledger",
                                             "decision": decision, "summary": summary,
                                             "assessment": {"model_skipped": True, "screening_policy": SCREENING_POLICY,
                                                            "risk_reasons": reasons}}, now)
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
        case = self.investigation_case(transfer_id, include_journal=True, include_turns=True)
        if case and case.get("sender_history"):
            case["bank_note"] = payer_checks.bank_note(case)
        return case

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
                            " The review finished too late for the sender cancellation window. The reservation was returned.",
                            "assessment": {**turn.get("assessment", {}), "return_reason": "too_late"}}
                    release_after = None
            if decision == "reverse" and evidence and not safety_reasons(evidence):
                default = "unavailable" if turn["agent"] == "system" else "review"
                evidence["return_reason"] = turn.get("assessment", {}).get("return_reason", default)
                if stage == "final":
                    db.execute("UPDATE transfers SET evidence = ? WHERE id = ?", (json.dumps(evidence), transfer_id))
            self.insert_turn(db, transfer_id, turn, now)
            if stage == "screen":
                if "risk" in turn.get("assessment", {}):
                    evidence["risk"] = turn["assessment"]["risk"]
                evidence["reasons"] = [turn["summary"]] if decision == "hold" else []
                assessment = turn.get("assessment", {})
                evidence["hold_reasons"] = (assessment.get("risk_reasons", []) + assessment.get("context_concerns", [])
                                            if decision == "hold" else [])
                db.execute("UPDATE transfers SET evidence = ? WHERE id = ?", (json.dumps(evidence), transfer_id))
                if decision == "hold":
                    db.execute(
                        """UPDATE payment_runs SET phase = 'deliberating', considered_hold = 1,
                               lease_token = NULL, leased_until = NULL WHERE transfer_id = ?""",
                        (transfer_id,),
                    )
                elif decision == "clear" and assessment.get("cooling_off") and self.cooling_seconds:
                    # Give a pressured sender time to think. expire() credits it unless they cancel or report.
                    evidence["cooling_off"] = True
                    db.execute("UPDATE transfers SET evidence = ? WHERE id = ?", (json.dumps(evidence), transfer_id))
                    self.insert_turn(db, transfer_id, {
                        "stage": "final", "agent": "waiting-period", "model": None, "audience": "Ledger", "decision": "settle",
                        "summary": "The sender confirmed this unusual payment. It waits before credit, and the sender can still cancel."}, now)
                    db.execute("""UPDATE payment_runs SET phase = 'deliberating', considered_hold = 1, release_after = ?,
                                      lease_token = NULL, leased_until = NULL WHERE transfer_id = ?""",
                               (min(now + self.cooling_seconds, row["expires_at"] - 5), transfer_id))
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
