from concurrent.futures import ThreadPoolExecutor
from http.client import IncompleteRead
import json
import time
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from autonomous_store import AutonomousStore
from demo_auth import DemoAuth
from laya_decisions import LayaDecisionEngine, MODEL, REVISION, SHADOW_POLICY
from operations import ledger_status
from orchestration import COORDINATOR, FACT_SCOPE, PaymentOrchestrator, REVIEW_GROUPS, REVIEW_ORDER, SPECIALIST_GROUP, TOOL
from payments import HISTORY_SAMPLE_SIZE, PAYER, PaymentError
import second_opinions
from specialists import LIGHTNING


class Provider:
    def __init__(self, agent, reply):
        self.model = LIGHTNING
        self.base_url = "https://integrate.api.nvidia.com/v1"
        self.agent = agent
        self.reply = reply
        self.inputs = []
        self.evidence = None  # By default, cite the first fact this agent can see.

    def complete(self, payload, timeout):
        self.inputs.append(json.loads(payload["messages"][-1]["content"]))
        fields = payload["tools"][0]["function"]["parameters"]["properties"]
        choices = fields["decision"]["enum"]
        decision = self.reply(choices)
        return {"choices": [{"message": {"tool_calls": [{"type": "function", "function": {
            "name": TOOL, "arguments": json.dumps({"decision": decision, "summary": self.agent + " assessment.",
                                                    "evidence": self.evidence or fields["evidence"]["items"]["enum"][:1]}),
        }}]}}]}


def checkpoint_response(stage, choice, probability=0.98):
    options = ("clear", "hold") if stage == "screen" else ("settle", "reverse")
    return {"model": MODEL, "revision": REVISION, "answer": {
        "choice": choice, "probabilities": {
            option: probability if option == choice else 1 - probability for option in options
        },
    }, "usage": {"input_tokens": 36, "output_tokens": 1}}


class LayaTransport:
    def __init__(self, final, screen):
        self.inputs = []
        self.results = {"screen": checkpoint_response("screen", screen),
                        "final": checkpoint_response("final", final)}

    def open(self, request, timeout):
        body = json.loads(request.data)
        self.inputs.append((request.full_url, body))
        result = self.results[body["stage"]]
        if isinstance(result, Exception):
            raise result
        return BytesIO(json.dumps(result).encode())


class AutonomyTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = AutonomousStore(Path(directory.name) / "payments.sqlite3", cooling_seconds=0, model_screen_min_paise=0)

    def orchestrator(self, final, screen="hold"):
        self.laya = LayaTransport(final, screen)
        transport = patch("laya_decisions.build_opener", return_value=self.laya)
        transport.start()
        self.addCleanup(transport.stop)
        coordinator = Provider(COORDINATOR, lambda choices: "settle")
        others = {agent: Provider(agent, lambda choices: "settle") for agent in REVIEW_ORDER if agent != COORDINATOR}
        return PaymentOrchestrator(self.store, coordinator, SimpleNamespace(models=others),
                                   decision_engine=LayaDecisionEngine())

    @staticmethod
    def process_payment(orchestrator):
        orchestrator.run_next()
        orchestrator.advise_next()

    @staticmethod
    def laya_turn(case):
        return next(turn for turn in case["turns"] if turn["stage"] == "opinion")

    def opinion(self, orchestrator, transfer_id, store=None):
        second_opinions.request(store or self.store, transfer_id, "bank")
        self.assertTrue(orchestrator.opinion_next())
        return (store or self.store).dialogue(transfer_id)

    def test_rules_return_a_concern_at_once_without_asking_any_reviewer(self):
        for scenario, amount, reason in (("reported_account", 45000, "reported this recipient"), ("new_device", 45000, "not used before"), ("new_account", 45000, "within the last 30 days")):
            for laya in ("clear", "hold"):
                with self.subTest(scenario=scenario, laya=laya):
                    store = AutonomousStore(self.store.path.with_name(f"{scenario}-{laya}.sqlite3"))
                    orchestrator = self.orchestrator("settle", screen=laya)
                    orchestrator.store = store
                    reference, _ = store.transfer("rent", amount, "first", scenario=scenario)
                    self.assertTrue(orchestrator.run_next())
                    case = store.dialogue(reference)
                    self.assertEqual((case["status"], case["return_reason"], len(case["turns"])), ("cancelled", "rules", 1))
                    self.assertIn(reason, case["turns"][0]["summary"])
                    self.assertTrue(all(not provider.inputs for provider in orchestrator.providers.values()))
                    self.assertEqual(store.receiver_receipt(reference, "rent")["credit_status"], "not_credited")
                    self.assertEqual(store.view("sender")["account"]["reserved"], 0)
                    self.assertIsNone(second_opinions.claim(store))
                    with self.assertRaisesRegex(PaymentError, "same facts would return it again"):
                        store.retry_reversed(reference, "rent", amount, True, "sender")

    def test_a_new_shopkeeper_can_take_small_payments(self):
        """A new account blocks only first payments above 200 rupees, and never excuses another danger sign."""
        for amount, scenario, status in ((20000, "new_account", "settled"), (20001, "new_account", "cancelled"), (4000, "new_account", "settled"), (4000, "reported_account", "cancelled"), (4000, "new_device", "cancelled")):
            with self.subTest(amount=amount, scenario=scenario):
                store = AutonomousStore(self.store.path.with_name(f"shop-{amount}-{scenario}.sqlite3"))
                orchestrator = self.orchestrator("settle", screen="clear")
                orchestrator.store = store
                reference, _ = store.transfer("rent", amount, "first", scenario=scenario)
                orchestrator.run_next()
                self.assertEqual(store.dialogue(reference)["status"], status)
        with self.assertRaises(PaymentError):
            self.store.transfer("canteen", 4000, "unknown", scenario="made_up")

    def test_opinions_never_change_a_decision_or_move_money(self):
        """Every reviewer disagrees with the rules, in both directions."""
        for scenario, status, vote in (("reported_account", "cancelled", "settle"), ("usual", "settled", "reverse")):
            with self.subTest(status=status):
                store = AutonomousStore(self.store.path.with_name(status + ".sqlite3"))
                orchestrator = self.orchestrator("settle", screen="clear")
                orchestrator.store = store
                for provider in orchestrator.providers.values():
                    provider.reply = lambda choices, vote=vote: vote
                reference, _ = store.transfer("canteen", 45000, "request", scenario=scenario)
                orchestrator.run_next()

                def money():
                    with store.connection() as db:
                        return [tuple(row) for table in ("accounts", "journal", "transfers", "payment_runs") for row in db.execute(f"SELECT * FROM {table} ORDER BY 1, 2")]
                before = money()
                case = self.opinion(orchestrator, reference, store)
                self.assertEqual((case["status"], case["second_opinion"]["status"]), (status, "complete"))
                self.assertEqual([turn["decision"] for turn in case["turns"] if turn["stage"] == "review"], [vote] * len(REVIEW_ORDER))
                self.assertEqual(money(), before)
                store.expire()
                self.assertFalse(orchestrator.run_next())
                self.assertEqual(money(), before)
                self.assertTrue(ledger_status(store.path)["balanced"])

    def test_no_ai_answer_can_reach_the_function_that_settles(self):
        reference, _ = self.store.transfer("canteen", 45000, "request")
        _, token = self.store.claim_run()
        turn = {"agent": COORDINATOR, "model": LIGHTNING, "audience": "Ledger", "summary": "Pay now."}
        for stage, decision in (("review", "settle"), ("final", "settle"), ("final", "reverse"), ("screen", "settle"), ("screen", "hold")):
            with self.subTest(stage=stage, decision=decision), self.assertRaises(ValueError):
                self.store.publish_turn(reference, token, {**turn, "stage": stage, "decision": decision})
        for stage, decision in (("screen", "clear"), ("final", "settle"), ("review", "clear")):
            with self.subTest(opinion=stage, decision=decision), self.assertRaises(ValueError):
                second_opinions.add(self.store, reference, token, {**turn, "stage": stage, "decision": decision})
        self.assertEqual(self.store.dialogue(reference)["status"], "screening")
        self.assertEqual(self.store.receiver_receipt(reference, "canteen")["credit_status"], "pending")

    def test_reviewers_work_in_order_blind_to_the_decision(self):
        reference, _ = self.store.transfer("canteen", 45000, "request", scenario="reported_account")
        orchestrator = self.orchestrator("settle")
        self.process_payment(orchestrator)
        barrier = Barrier(len(SPECIALIST_GROUP))
        for agent in SPECIALIST_GROUP:  # Specialists must run side by side, or this times out.
            orchestrator.providers[agent].reply = lambda choices: barrier.wait(timeout=5) and "settle" or "settle"
        case = self.opinion(orchestrator, reference)
        self.assertEqual([turn["agent"] for turn in case["turns"]], ["rules", "laya", *REVIEW_ORDER])
        before = []
        for group in REVIEW_GROUPS:
            for name in group:
                sent = orchestrator.providers[name].inputs[0]
                self.assertEqual([turn["agent"] for turn in sent["prior_advisories"]], before)
                self.assertNotRegex(json.dumps(sent), "cancelled|Fixed rules|returned this payment|laya")
            before = [*before, *group]
        for agent, scope in FACT_SCOPE.items():
            self.assertEqual(set(orchestrator.providers[agent].inputs[0]["case_facts"]), set(scope))
        self.assertEqual(orchestrator.providers["policy-explainer"].inputs[0]["case_facts"]["recipient_account"]["scam_reports_90d"], 3)
        self.assertEqual(orchestrator.providers[COORDINATOR].inputs[0]["case_facts"], {"sender_reported_safety_concerns": []})

    def test_an_opinion_is_paid_for_once_and_can_be_finished_after_an_outage(self):
        reference, _ = self.store.transfer("canteen", 45000, "request", scenario="reported_account")
        orchestrator = self.orchestrator("settle")
        with self.assertRaisesRegex(PaymentError, "still checking"):
            second_opinions.request(self.store, reference, "bank")
        self.process_payment(orchestrator)
        with self.assertRaises(PaymentError):
            second_opinions.request(self.store, "0" * 32, "bank")
        failing = orchestrator.providers.pop("case-brief")
        with ThreadPoolExecutor(max_workers=6) as clicks:
            list(clicks.map(lambda _: second_opinions.request(self.store, reference, "bank"), range(6)))
        self.assertTrue(orchestrator.opinion_next())
        self.assertFalse(orchestrator.opinion_next())
        case = self.store.dialogue(reference)
        self.assertEqual((case["status"], case["second_opinion"]["status"]), ("cancelled", "incomplete"))
        orchestrator.providers["case-brief"] = failing
        case = self.opinion(orchestrator, reference)
        self.assertEqual((case["second_opinion"]["status"], len(case["turns"])), ("complete", len(REVIEW_ORDER) + 2))
        # The specialists are not asked twice. The coordinator is, because it had not seen the missing view.
        self.assertEqual({name: len(provider.inputs) for name, provider in orchestrator.providers.items()},
                         {**dict.fromkeys(SPECIALIST_GROUP, 1), "case-brief": 1, "policy-explainer": 2, COORDINATOR: 2})
        self.assertIn("case-brief", [turn["agent"] for turn in orchestrator.providers[COORDINATOR].inputs[1]["prior_advisories"]])
        second_opinions.request(self.store, reference, "bank")
        self.assertFalse(orchestrator.opinion_next())

    def test_opinion_queue_is_limited_and_a_lost_worker_cannot_write_twice(self):
        orchestrator = self.orchestrator("settle", screen="clear")
        references = [self.store.transfer("canteen", 30000 + index, str(index))[0] for index in range(4)]
        for _ in references:
            orchestrator.run_next()
        for reference in references[:3]:
            second_opinions.request(self.store, reference, "bank")
        with self.assertRaises(PaymentError) as full:
            second_opinions.request(self.store, references[3], "bank")
        self.assertEqual(full.exception.status, 429)
        reference, abandoned = second_opinions.claim(self.store)
        turn = {"stage": "review", "agent": COORDINATOR, "model": LIGHTNING, "audience": "Bank staff", "decision": "settle", "summary": "Saved before the worker stopped."}
        self.assertTrue(second_opinions.add(self.store, reference, abandoned, turn))
        with self.store.connection() as db:
            db.execute("UPDATE second_opinions SET leased_until = 0 WHERE transfer_id = ?", (reference,))
        self.assertEqual(second_opinions.claim(self.store)[0], reference)
        self.assertFalse(second_opinions.add(self.store, reference, abandoned, {**turn, "agent": "case-brief"}))
        with self.store.connection() as db:
            db.execute("UPDATE second_opinions SET leased_until = 0 WHERE transfer_id = ?", (reference,))
        orchestrator.opinion_next()
        self.assertEqual(orchestrator.providers[COORDINATOR].inputs, [])
        self.assertEqual(self.store.dialogue(reference)["second_opinion"]["status"], "complete")

    def test_a_busy_reviewer_never_delays_a_payment(self):
        orchestrator = self.orchestrator("settle", screen="clear")
        first, _ = self.store.transfer("canteen", 45000, "first")
        orchestrator.run_next()
        second_opinions.request(self.store, first, "bank")
        started, finish = Event(), Event()

        def slow(choices):
            started.set()
            finish.wait(timeout=5)
            return "settle"
        orchestrator.providers[SPECIALIST_GROUP[0]].reply = slow
        with ThreadPoolExecutor(max_workers=1) as worker:
            work = worker.submit(orchestrator.opinion_next)
            try:
                self.assertTrue(started.wait(timeout=5))
                ordinary, _ = self.store.transfer("canteen", 45100, "ordinary")
                orchestrator.run_next()
                self.assertEqual(self.store.receiver_receipt(ordinary, "canteen")["credit_status"], "credited")
            finally:
                finish.set()
            work.result(timeout=5)

    def test_a_frozen_laya_delays_nobody(self):
        orchestrator = self.orchestrator("settle", screen="clear")
        frozen, thaw = Event(), Event()

        def never_answers(*_):
            frozen.set()
            thaw.wait(timeout=5)
            raise TimeoutError
        first, _ = self.store.transfer("canteen", 45000, "first")
        orchestrator.run_next()
        self.assertEqual(self.store.receiver_receipt(first, "canteen")["credit_status"], "credited")
        self.assertFalse(self.laya.inputs)  # The money moved before any model was asked.
        with patch.object(LayaDecisionEngine, "decide", never_answers), ThreadPoolExecutor(max_workers=1) as worker:
            work = worker.submit(orchestrator.advise_next)
            try:
                self.assertTrue(frozen.wait(timeout=5))
                for index in range(3):
                    reference, _ = self.store.transfer("canteen", 45100 + index, str(index))
                    orchestrator.run_next()
                    self.assertEqual(self.store.dialogue(reference)["status"], "settled")
            finally:
                thaw.set()
            self.assertTrue(work.result(timeout=5))

    def test_unfounded_and_invented_reviewer_answers_are_not_counted_as_support(self):
        for evidence, decision in ((["screening_risk_reasons"], "uncertain"), (["bank_confirmation"], "unavailable")):
            with self.subTest(evidence=evidence):
                reference, _ = self.store.transfer("canteen", 45000, decision, scenario="reported_account")
                orchestrator = self.orchestrator("settle")
                orchestrator.providers[COORDINATOR].evidence = evidence
                self.process_payment(orchestrator)
                self.assertEqual(self.opinion(orchestrator, reference)["turns"][-1]["decision"], decision)

    def test_reported_coercion_stops_even_routine_payment_and_prevents_retry(self):
        signals = ["pay_to_receive", "remote_access"]
        transfer, _ = self.store.transfer("canteen", 45000, "request", safety_signals=signals)
        self.assertEqual(self.store.transfer("canteen", 45000, "request", safety_signals=signals[::-1]),
                         (transfer, False))
        with self.assertRaises(PaymentError) as mismatch:
            self.store.transfer("canteen", 45000, "request")
        self.assertEqual(mismatch.exception.status, 409)
        orchestrator = self.orchestrator("settle", screen="clear")
        self.process_payment(orchestrator)
        case = self.store.dialogue(transfer)
        self.assertEqual(case["status"], "cancelled")
        self.assertTrue(case["turns"][0]["assessment"]["model_skipped"])
        self.assertFalse(self.laya.inputs)
        self.assertTrue(all(not provider.inputs for provider in orchestrator.providers.values()))
        self.assertEqual(case["turns"][-1]["decision"], "reverse")
        self.assertEqual(case["turns"][0]["assessment"]["risk_reasons"], case["safety_review"])
        self.assertEqual(self.store.receiver_receipt(transfer, "canteen")["credit_status"], "not_credited")
        self.assertEqual(self.store.view("sender")["account"]["reserved"], 0)
        with self.assertRaises(PaymentError) as refusal:
            self.store.retry_reversed(transfer, "canteen", 45000, True, "sender")
        self.assertEqual(refusal.exception.status, 409)
        repeated, _ = self.store.transfer("canteen", 45000, "fresh-reference")
        unrelated, _ = self.store.transfer("rent", 45000, "another-payee")
        self.assertTrue(self.store.dialogue(repeated)["safety_review"])
        self.assertFalse(self.store.dialogue(unrelated)["safety_review"])
        with self.store.connection() as db:
            evidence = self.store.collect_evidence(db, "canteen", 45000, time.time() + 601, legacy_signals=False)
        self.assertFalse(evidence["recent_safety_report"])

    def test_clear_uses_laya_without_calling_hosted_reviewers(self):
        transfer_id, _ = self.store.transfer("canteen", 45000, "request")
        orchestrator = self.orchestrator("reverse", screen="clear")
        self.process_payment(orchestrator)
        case = self.store.dialogue(transfer_id)
        self.assertEqual(case["status"], "settled")
        self.assertFalse(case["considered_hold"])
        self.assertEqual([(turn["agent"], turn["decision"]) for turn in case["turns"]], [("rules", "clear"), ("laya", "clear")])
        self.assertEqual(case["risk"], self.laya_turn(case)["assessment"]["risk"])
        self.assertTrue(case["risk"]["advisory"])
        self.assertEqual(self.store.view("bank")["transfers"][0]["risk"], case["risk"])
        self.assertNotIn("risk", self.store.view("sender")["transfers"][0])
        self.assertNotIn("risk", self.store.view("receiver", "canteen")["transfers"][0])
        self.assertTrue(all(not provider.inputs for provider in orchestrator.providers.values()))
        self.assertEqual([body["stage"] for _, body in self.laya.inputs], ["screen"])

    def test_routine_recipient_payments_clear_on_contextual_confidence(self):
        for amount in (5000, 45000, 100000):
            with self.subTest(amount=amount):
                transfer_id, _ = self.store.transfer("canteen", amount, str(amount))
                orchestrator = self.orchestrator("reverse", screen="clear")
                self.laya.results["screen"] = checkpoint_response("screen", "clear", probability=.60)
                self.process_payment(orchestrator)
                case = self.store.dialogue(transfer_id)
                self.assertEqual((case["status"], case["turns"][0]["decision"]), ("settled", "clear"))
                self.assertTrue(self.laya_turn(case)["assessment"]["routine_history"])
                self.assertTrue(all(not provider.inputs for provider in orchestrator.providers.values()))

    def test_same_amount_is_screened_against_each_recipients_history(self):
        payment = 1842000
        now = time.time()
        with self.store.transaction() as db:
            db.executemany("INSERT INTO prior_payments VALUES (?, ?, ?, ?)",
                           [(PAYER, "rent", amount, now - 86400 * month)
                            for month, amount in enumerate((1790000, 1830000, 1875000, 1810000), start=1)])
        rent_id, _ = self.store.transfer("rent", payment, "established")
        canteen_id, _ = self.store.transfer("canteen", payment, "outlier")
        orchestrator = self.orchestrator("reverse", screen="clear")
        self.laya.results["screen"] = checkpoint_response("screen", "clear", probability=.80)
        self.process_payment(orchestrator)
        self.process_payment(orchestrator)
        rent, canteen = (self.store.dialogue(ident) for ident in (rent_id, canteen_id))
        self.assertEqual((rent["status"], rent["considered_hold"]), ("settled", False))
        self.assertEqual(self.laya_turn(rent)["assessment"]["choice_minimum"], .70)
        self.assertIn("within 2%", self.laya.inputs[0][1]["state"])
        self.assertEqual((canteen["status"], canteen["return_reason"]), ("cancelled", "unconfirmed"))
        self.assertIn("Amount far exceeds", canteen["turns"][0]["summary"])

    def test_large_sender_history_still_recognises_an_infrequent_recipient(self):
        now = time.time()
        with self.store.transaction() as db:
            db.executemany(
                "INSERT INTO prior_payments VALUES (?, ?, ?, ?)",
                [(PAYER, "canteen", 39000, now - 1200 - index) for index in range(HISTORY_SAMPLE_SIZE + 50)]
                + [(PAYER, "rent", 1820000, now - 86400 * month) for month in (30, 60, 90)],
            )
            evidence = self.store.collect_evidence(db, "rent", 1830000, now, legacy_signals=False)["sender_history"]
        self.assertEqual(evidence["prior_payments"], HISTORY_SAMPLE_SIZE)
        self.assertEqual(evidence["median_paise"], 39000)
        self.assertEqual(evidence["recipient_prior_payments"], 3)
        self.assertEqual(evidence["recipient_median_paise"], 1820000)
        self.assertFalse(evidence["first_payment_to_recipient"])

    def test_an_unconfirmed_warning_returns_the_payment_even_when_laya_says_clear(self):
        scenarios = [("canteen", 4500000, "Amount far exceeds"),
                     ("rent", 600000, "Large first payment"),
                     ("new-recipient", 50000, "recent burst")]
        for payee, amount, expected_reason in scenarios:
            with self.subTest(payee=payee):
                transfer_id, _ = self.store.transfer(payee, amount, payee)
                orchestrator = self.orchestrator("reverse", screen="clear")
                self.process_payment(orchestrator)
                case = self.store.dialogue(transfer_id)
                screen = case["turns"][0]
                self.assertTrue(case["considered_hold"])
                self.assertEqual((case["status"], screen["decision"], self.laya_turn(case)["decision"]), ("cancelled", "reverse", "clear"))
                self.assertIn(expected_reason, screen["summary"])
                self.assertTrue(all(not provider.inputs for provider in orchestrator.providers.values()))

    def test_rapid_payments_do_not_use_the_routine_path(self):
        for attempt in range(5):
            case_id, _ = self.store.transfer("canteen", 65000, f"velocity-{attempt}")
            _, token = self.store.claim_run()
            self.store.publish_turn(case_id, token, {"agent": "laya", "stage": "screen", "decision": "clear",
                                                    "model": MODEL, "summary": "Routine payment.", "audience": "Ledger"})
        case_id, _ = self.store.transfer("canteen", 5000, "velocity-final")
        orchestrator = self.orchestrator("reverse", screen="clear")
        self.process_payment(orchestrator)
        case = self.store.dialogue(case_id)
        self.assertTrue(case["considered_hold"])
        self.assertIn("Unusually rapid", case["turns"][0]["summary"])

    def test_cross_recipient_volume_uses_distinct_destinations_including_current(self):
        for i, payee in enumerate(("canteen", "rent", "canteen", "rent")):
            self.store.transfer(payee, 60000, f"prior-{i}")
        ref, _ = self.store.transfer("new-recipient", 60000, "third")
        case = self.store.dialogue(ref)
        self.assertEqual(case["sender_history"]["recent_distinct_recipients_10m"], 2)
        result = checkpoint_response("screen", "clear")
        turn = LayaDecisionEngine.validate(result, "screen", case)
        self.assertIn("across several recipients", turn["summary"])
        # A payment to either of the two existing recipients cannot inflate the destination count.
        case["sender_history"]["recent_payments_to_recipient_10m"] = 2
        self.assertNotIn("across several recipients", LayaDecisionEngine.validate(result, "screen", case)["summary"])

    def test_recurring_rush_is_context_for_a_second_opinion(self):
        now = time.time()
        with self.store.transaction() as db:
            db.executemany("INSERT INTO prior_payments VALUES (?, 'new-recipient', 10000, ?)",
                           [(f"shopper-{i % 6}", now - day * 86400 - 300)
                            for day in (1, 3, 6) for i in range(8)]
                           + [("outside", now - 86400 - 3600)])
        ref, _ = self.store.transfer("new-recipient", 12500, "rush")
        worker = self.orchestrator("reverse", screen="clear")
        self.process_payment(worker)
        self.assertEqual(self.store.dialogue(ref)["status"], "cancelled")
        self.opinion(worker, ref)
        expected = [6, 0, 6, 0, 0, 6, 0]
        facts = worker.providers["case-brief"].inputs[0]["case_facts"]
        self.assertEqual(facts["recipient_activity"]["same_half_hour_previous_7_days"], expected)
        self.assertNotIn("shopper-", json.dumps(facts))

    def test_three_elevated_payments_use_average_and_recipient_history(self):
        for i, amount in enumerate((80000, 82000)):
            self.store.transfer("canteen", amount, f"split-{i}")
        ref, _ = self.store.transfer("canteen", 60000, "third")
        case = self.store.dialogue(ref)
        result = checkpoint_response("screen", "clear")
        turn = LayaDecisionEngine.validate(result, "screen", case)
        self.assertEqual(turn["decision"], "hold")
        self.assertIn("add up", turn["summary"])
        case["amount"] = 48500
        self.assertEqual(LayaDecisionEngine.validate(result, "screen", case)["decision"], "clear")

    def test_one_large_transfer_does_not_turn_small_purchases_into_a_spending_burst(self):
        self.store.transfer("rent", 1812500, "monthly-rent")
        for attempt in range(5):
            self.store.transfer("canteen", 23000 + attempt * 1000, f"small-{attempt}")
        case_id, _ = self.store.transfer("canteen", 31400, "ordinary-payment")
        orchestrator = self.orchestrator("reverse", screen="clear")
        decision = orchestrator.decision_engine.decide("screen", self.store.dialogue(case_id), [], 12)
        self.assertEqual(decision["decision"], "clear")
        self.assertEqual(decision["assessment"]["risk_reasons"], [])

    def test_small_payment_burst_clears_until_combined_value_becomes_unusual(self):
        for attempt in range(5):
            case_id, _ = self.store.transfer("canteen", 4000, f"small-{attempt}")
            _, token = self.store.claim_run()
            self.store.publish_turn(case_id, token, {"agent": "laya", "stage": "screen", "decision": "clear",
                                                    "model": MODEL, "summary": "Routine payment.", "audience": "Ledger"})
        small_id, _ = self.store.transfer("canteen", 17700, "small-burst")
        orchestrator = self.orchestrator("reverse", screen="clear")
        self.process_payment(orchestrator)
        small = self.store.dialogue(small_id)
        self.assertEqual((small["status"], small["considered_hold"]), ("settled", False))
        self.assertEqual(small["sender_history"]["recipient_median_paise"], 48500)
        for attempt in range(3):
            self.store.transfer("canteen", 80000, f"split-{attempt}")
        outlier_id, _ = self.store.transfer("canteen", 89000, "split-total")
        turn = orchestrator.decision_engine.decide("screen", self.store.dialogue(outlier_id), [], 12)
        self.assertEqual((turn["assessment"]["raw_choice"], turn["decision"]), ("clear", "hold"))
        self.assertTrue(any("add up" in reason for reason in turn["assessment"]["risk_reasons"]))

    def test_small_quiet_first_payment_can_clear_but_recipient_burst_cannot(self):
        quiet_id, _ = self.store.transfer("rent", 21900, "quiet-first")
        flagged_id, _ = self.store.transfer("new-recipient", 21900, "recipient-burst")
        orchestrator = self.orchestrator("reverse", screen="clear")
        self.laya.results["screen"] = checkpoint_response("screen", "clear", probability=.63)
        self.process_payment(orchestrator)
        self.process_payment(orchestrator)
        quiet, flagged = (self.store.dialogue(ident) for ident in (quiet_id, flagged_id))
        self.assertEqual((quiet["status"], quiet["considered_hold"]), ("settled", False))
        self.assertTrue(self.laya_turn(quiet)["assessment"]["quiet_first_payment"])
        self.assertTrue(flagged["considered_hold"])
        self.assertIn("recent burst", flagged["turns"][0]["summary"])

    def test_shadow_hold_is_recorded_without_delaying_credit(self):
        transfer_id, _ = self.store.transfer("rent", 21900, "quiet-first")
        orchestrator = self.orchestrator("reverse", screen="clear")
        self.laya.results["screen"] = checkpoint_response("screen", "clear", probability=.63)

        orchestrator.run_next()
        self.assertEqual(self.store.receiver_receipt(transfer_id, "rent")["credit_status"], "credited")
        orchestrator.advise_next()

        case = self.store.dialogue(transfer_id)
        screening = case["turns"][0]
        self.assertEqual((case["status"], screening["decision"]), ("settled", "clear"))
        self.assertEqual(self.laya_turn(case)["assessment"]["shadow"], {"policy": SHADOW_POLICY, "decision": "hold",
                                                             "clear_probability": .63, "minimum_to_clear": .70})
        self.assertEqual(self.store.receiver_receipt(transfer_id, "rent")["credit_status"], "credited")
        self.assertEqual(len(self.laya.inputs), 1)
        self.assertEqual(self.store.shadow_summary(SHADOW_POLICY), {
            "policy": SHADOW_POLICY, "window": 100, "screenings": 1, "scored": 1,
            "active_holds": 0, "shadow_holds": 1, "differences": 1,
        })
        self.assertEqual(self.store.shadow_summary("retired-policy")["scored"], 0)

    def test_steady_incoming_traffic_supports_a_small_first_payment(self):
        now = time.time()
        with self.store.transaction() as db:
            db.executemany("INSERT INTO prior_payments VALUES (?, ?, ?, ?)",
                           [(f"steady-{i}", "rent", 35000, now - age * 60)
                            for i, age in enumerate((10, 22, 45, 75, 94, 120, 250, 350))])
        case_id, _ = self.store.transfer("rent", 26000, "steady")
        orchestrator = self.orchestrator("reverse", screen="clear")
        self.laya.results["screen"] = checkpoint_response("screen", "clear", probability=.64)
        orchestrator.run_next()
        self.assertEqual(self.store.dialogue(case_id)["status"], "settled")

    def test_repeated_above_typical_payments_can_hold_at_moderate_total(self):
        for index in range(2):
            self.store.transfer("canteen", 82000, f"previous-{index}")
        reference, _ = self.store.transfer("canteen", 81000, "next")
        orchestrator = self.orchestrator("reverse", screen="clear")
        turn = orchestrator.decision_engine.decide("screen", self.store.dialogue(reference), [], 12)
        self.assertEqual(turn["decision"], "hold")
        self.assertTrue(any("add up" in reason for reason in turn["assessment"]["risk_reasons"]))

    def test_laya_outage_keeps_the_rules_without_stopping_honest_payments(self):
        for index, failure in enumerate((
            TimeoutError("Laya service did not answer"), IncompleteRead(b'{"answer":', 30),
            dict(checkpoint_response("screen", "clear"), revision="wrong"),
            dict(checkpoint_response("screen", "clear"), usage={"truncated": True}),
            {**checkpoint_response("screen", "clear"), "answer": {"choice": "clear", "probabilities": {"clear": 10 ** 500, "hold": 0}}},
        )):
            with self.subTest(failure=str(failure)[:40]):
                store = AutonomousStore(self.store.path.with_name(f"outage-{index}.sqlite3"), cooling_seconds=0, model_screen_min_paise=0)
                orchestrator = self.orchestrator("settle", screen="clear")
                orchestrator.store = store
                self.laya.results["screen"] = failure
                routine, _ = store.transfer("canteen", 45000, "routine")
                orchestrator.run_next()
                self.assertTrue(orchestrator.advise_next())
                case = store.dialogue(routine)
                self.assertEqual(len(case["turns"]), 1)
                self.assertEqual((case["status"], case["turns"][0]["agent"]), ("settled", "rules"))
                for key, amount, scenario in (("reported", 45000, "reported_account"), ("unusual", 4500000, "usual")):
                    risky, _ = store.transfer("canteen", amount, key, scenario=scenario)
                    orchestrator.run_next()
                    self.assertEqual(store.dialogue(risky)["status"], "cancelled")

    def test_laya_doubt_alone_does_not_hold_a_payment(self):
        reference, _ = self.store.transfer("canteen", 45000, "doubt")
        orchestrator = self.orchestrator("settle", screen="hold")
        self.process_payment(orchestrator)
        case = self.store.dialogue(reference)
        self.assertEqual((case["status"], self.laya_turn(case)["decision"]), ("settled", "hold"))
        self.assertIn("Fixed rules found nothing unusual", case["turns"][0]["summary"])
        self.assertTrue(all(not provider.inputs for provider in orchestrator.providers.values()))

    def test_expiry_blocks_late_writes(self):
        transfer_id, _ = self.store.transfer("canteen", 1000000, "request")
        _, token = self.store.claim_run()
        with self.store.connection() as db:
            db.execute("UPDATE transfers SET expires_at=1 WHERE id=?", (transfer_id,))
        self.store.expire()
        late = {"stage": "screen", "agent": "laya", "model": None, "audience": "Ledger", "decision": "clear", "summary": "Late decision"}
        self.assertFalse(self.store.publish_turn(transfer_id, token, late))
        self.assertEqual(self.store.dialogue(transfer_id)["status"], "expired")
        self.assertEqual(self.store.view("sender")["account"]["reserved"], 0)

    def test_operator_switch_persists_until_logout_without_elevating_sender(self):
        signins = self.store.path.with_suffix(".signins.json")
        auth = DemoAuth(self.store, signins)
        passwords = json.loads(signins.read_text())
        bank, _ = auth.sign_in("bank", passwords["bank"], None, remember=True)
        header = auth.cookie(bank, remember=True)
        self.assertIn("Max-Age=31536000", header)
        self.assertEqual(auth.switch(header, "canteen")["account"], "canteen")
        self.assertEqual(DemoAuth(self.store, signins).session(header)["username"], "canteen")
        self.assertEqual(auth.switch(header, "bank")["role"], "bank")
        auth.sign_out(header)
        self.assertIsNone(auth.session(header))
        sender, _ = auth.sign_in("sender", passwords["sender"], None)
        with self.assertRaises(PaymentError):
            auth.switch(auth.cookie(sender), "bank")
