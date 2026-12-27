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
from orchestration import COORDINATOR, FACT_SCOPE, PaymentOrchestrator, REVIEW_GROUPS, REVIEW_ORDER, SPECIALIST_GROUP, TOOL
from payments import HISTORY_SAMPLE_SIZE, PAYER, PaymentError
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
        self.store = AutonomousStore(Path(directory.name) / "payments.sqlite3", held_release_seconds=0, model_screen_min_paise=0)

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
        orchestrator.run_next("screening")
        orchestrator.run_next("deliberating")

    def test_panel_responds_in_order_and_settles_only_once(self):
        transfer_id, _ = self.store.transfer("canteen", 45000, "request", scenario="reported_account")
        self.assertEqual(self.store.investigation_case(transfer_id)["status"], "screening")
        self.assertEqual(self.store.transfer("canteen", 45000, "request", scenario="reported_account"), (transfer_id, False))
        with self.assertRaises(PaymentError):
            self.store.resolve(transfer_id, "release", "bypass", True)
        orchestrator = self.orchestrator("settle")
        peer_barrier = Barrier(len(SPECIALIST_GROUP))

        def peer_reply(choices):
            peer_barrier.wait(timeout=5)
            return "settle"

        for agent in SPECIALIST_GROUP:
            orchestrator.providers[agent].reply = peer_reply
        self.process_payment(orchestrator)
        case = self.store.dialogue(transfer_id)
        self.assertEqual(case["status"], "settled")
        self.assertTrue(case["considered_hold"])
        self.assertEqual([turn["agent"] for turn in case["turns"]], ["laya", *REVIEW_ORDER, "laya"])
        self.assertEqual([turn["model"] for turn in case["turns"]], [MODEL, *([LIGHTNING] * len(REVIEW_ORDER)), MODEL])
        self.assertEqual(case["turns"][-1]["assessment"]["checkpoint_revision"], REVISION)
        self.assertEqual(case["turns"][-1]["assessment"]["probabilities"]["settle"], 0.98)
        self.assertEqual([body["stage"] for _, body in self.laya.inputs], ["screen", "final"])
        self.assertTrue(all(url.endswith("/v1/decision") for url, _ in self.laya.inputs))
        decision_evidence = self.laya.inputs[-1][1]["state"]
        prior_stages = []
        for group in REVIEW_GROUPS:
            for name in group:
                discussion = orchestrator.providers[name].inputs[0]["prior_advisories"]
                self.assertEqual([turn["agent"] for turn in discussion], prior_stages)
                cited = FACT_SCOPE.get(name, ["payment_history"])[0]
                self.assertIn(f"{name}: settle. Evidence categories: {cited}.", decision_evidence)
                self.assertNotIn(name + " assessment.", decision_evidence)
            prior_stages.extend(group)
        self.assertIn("Screening recorded no material rule-based warning.", decision_evidence)
        self.assertEqual(self.store.view("receiver", "canteen")["account"]["available"], 45000)
        self.process_payment(orchestrator)
        self.assertEqual(len(self.store.dialogue(transfer_id)["turns"]), len(REVIEW_ORDER) + 2)
        self.assertEqual(self.store.view("sender")["account"]["reserved"], 0)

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
        self.assertEqual([(turn["agent"], turn["decision"]) for turn in case["turns"]], [("laya", "clear")])
        self.assertEqual(case["risk"], case["turns"][0]["assessment"]["risk"])
        self.assertTrue(case["risk"]["advisory"])
        self.assertEqual(self.store.view("bank")["transfers"][0]["risk"], case["risk"])
        self.assertNotIn("risk", self.store.view("sender")["transfers"][0])
        self.assertNotIn("risk", self.store.view("receiver", "canteen")["transfers"][0])
        self.assertTrue(all(not provider.inputs for provider in orchestrator.providers.values()))
        self.assertEqual([body["stage"] for _, body in self.laya.inputs], ["screen"])

    def test_routine_payment_settles_while_both_review_workers_are_busy(self):
        orchestrator = self.orchestrator("reverse")
        held = [self.store.transfer(payee, 45000, payee, scenario="reported_account")[0]
                for payee in ("rent", "new-recipient")]
        for _ in held:
            orchestrator.run_next("screening")
        reviewer_started = Barrier(3)
        finish_review = Event()

        def wait_for_review(choices):
            reviewer_started.wait(timeout=5)
            if not finish_review.wait(timeout=5):
                raise TimeoutError("Test did not release the reviewers.")
            return "reverse"

        for provider in orchestrator.providers.values():
            provider.reply = lambda choices: "reverse"
        orchestrator.providers[SPECIALIST_GROUP[0]].reply = wait_for_review
        with ThreadPoolExecutor(max_workers=2) as workers:
            reviews = [workers.submit(orchestrator.run_next, "deliberating") for _ in held]
            try:
                reviewer_started.wait(timeout=5)
                ordinary, _ = self.store.transfer("canteen", 3725, "ordinary")
                self.laya.results["screen"] = checkpoint_response("screen", "clear")
                orchestrator.run_next("screening")
                self.assertEqual(self.store.receiver_receipt(ordinary, "canteen")["credit_status"], "credited")
                self.assertTrue(all(self.store.dialogue(case)["status"] == "held" for case in held))
            finally:
                finish_review.set()
            for review in reviews:
                review.result(timeout=5)
        self.assertTrue(all(self.store.dialogue(case)["status"] == "cancelled" for case in held))
        self.assertEqual(self.store.view("sender")["account"]["reserved"], 0)

    def test_cancellation_fences_in_flight_peer_reviews(self):
        transfer, _ = self.store.transfer("canteen", 45000, "peer-cancellation", scenario="reported_account")
        orchestrator = self.orchestrator("settle")
        orchestrator.run_next("screening")
        started = Barrier(len(SPECIALIST_GROUP) + 1)
        finish = Event()

        def peer_reply(choices):
            started.wait(timeout=5)
            if not finish.wait(timeout=5):
                raise TimeoutError("Test did not release the reviewers.")
            return "settle"

        for agent in SPECIALIST_GROUP:
            orchestrator.providers[agent].reply = peer_reply
        with ThreadPoolExecutor(max_workers=1) as worker:
            work = worker.submit(orchestrator.run_next, "deliberating")
            try:
                started.wait(timeout=5)
                self.store.cancel_pending(transfer, "sender")
            finally:
                finish.set()
            work.result(timeout=5)
        case = self.store.dialogue(transfer)
        self.assertEqual(case["status"], "cancelled")
        self.assertEqual([turn["agent"] for turn in case["turns"]], ["laya", "sender"])
        self.assertEqual(self.store.receiver_receipt(transfer, "canteen")["credit_status"], "not_credited")
        self.assertEqual(self.store.view("sender")["account"]["reserved"], 0)

    def test_routine_recipient_payments_clear_on_contextual_confidence(self):
        for amount in (5000, 45000, 100000):
            with self.subTest(amount=amount):
                transfer_id, _ = self.store.transfer("canteen", amount, str(amount))
                orchestrator = self.orchestrator("reverse", screen="clear")
                self.laya.results["screen"] = checkpoint_response("screen", "clear", probability=.60)
                self.process_payment(orchestrator)
                case = self.store.dialogue(transfer_id)
                screen, = case["turns"]
                self.assertEqual((case["status"], screen["decision"]), ("settled", "clear"))
                self.assertTrue(screen["assessment"]["routine_history"])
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
        orchestrator.providers[COORDINATOR].reply = lambda choices: "reverse"
        self.laya.results["screen"] = checkpoint_response("screen", "clear", probability=.80)
        self.process_payment(orchestrator)
        self.process_payment(orchestrator)
        rent, canteen = (self.store.dialogue(ident) for ident in (rent_id, canteen_id))
        self.assertEqual((rent["status"], rent["considered_hold"]), ("settled", False))
        self.assertEqual(rent["turns"][0]["assessment"]["choice_minimum"], .70)
        self.assertIn("within 2%", self.laya.inputs[0][1]["state"])
        self.assertEqual((canteen["status"], canteen["considered_hold"]), ("cancelled", True))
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

    def test_screening_retains_holds_when_model_is_clear_but_evidence_is_risky(self):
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
                self.assertEqual((screen["assessment"]["raw_choice"], screen["decision"]), ("clear", "hold"))
                self.assertIn(expected_reason, screen["summary"])
                self.assertTrue(orchestrator.providers[COORDINATOR].inputs)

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

    def test_recurring_rush_is_context_for_review(self):
        now = time.time()
        with self.store.transaction() as db:
            db.executemany("INSERT INTO prior_payments VALUES (?, 'new-recipient', 10000, ?)",
                           [(f"shopper-{i % 6}", now - day * 86400 - 300)
                            for day in (1, 3, 6) for i in range(8)]
                           + [("outside", now - 86400 - 3600)])
        ref, _ = self.store.transfer("new-recipient", 12500, "rush")
        worker = self.orchestrator("reverse", screen="clear")
        worker.providers[COORDINATOR].reply = lambda choices: "reverse"
        self.process_payment(worker)
        case = self.store.dialogue(ref)
        self.assertTrue(case["considered_hold"])
        self.assertEqual(case["status"], "cancelled")
        expected = [6, 0, 6, 0, 0, 6, 0]
        facts = worker.providers["case-brief"].inputs[0]["case_facts"]
        self.assertEqual(facts["recipient_activity"]["same_half_hour_previous_7_days"], expected)
        self.assertIn(str(expected), self.laya.inputs[-1][1]["state"])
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
        self.assertTrue(quiet["turns"][0]["assessment"]["quiet_first_payment"])
        self.assertTrue(flagged["considered_hold"])
        self.assertIn("recent burst", flagged["turns"][0]["summary"])

    def test_shadow_hold_is_recorded_without_delaying_credit(self):
        transfer_id, _ = self.store.transfer("rent", 21900, "quiet-first")
        orchestrator = self.orchestrator("reverse", screen="clear")
        self.laya.results["screen"] = checkpoint_response("screen", "clear", probability=.63)

        orchestrator.run_next("screening")

        case = self.store.dialogue(transfer_id)
        screening = case["turns"][0]
        self.assertEqual((case["status"], screening["decision"]), ("settled", "clear"))
        self.assertEqual(screening["assessment"]["shadow"], {"policy": SHADOW_POLICY, "decision": "hold",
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
        orchestrator.run_next("screening")
        self.assertEqual(self.store.dialogue(case_id)["status"], "settled")

    def test_repeated_above_typical_payments_can_hold_at_moderate_total(self):
        for index in range(2):
            self.store.transfer("canteen", 82000, f"previous-{index}")
        reference, _ = self.store.transfer("canteen", 81000, "next")
        orchestrator = self.orchestrator("reverse", screen="clear")
        turn = orchestrator.decision_engine.decide("screen", self.store.dialogue(reference), [], 12)
        self.assertEqual(turn["decision"], "hold")
        self.assertTrue(any("add up" in reason for reason in turn["assessment"]["risk_reasons"]))

    def test_missing_specialist_reverses_and_restores_reservation(self):
        transfer_id, _ = self.store.transfer("rent", 2000000, "request")
        orchestrator = self.orchestrator("settle")
        del orchestrator.providers["signal-analyst"]
        self.process_payment(orchestrator)
        case = self.store.dialogue(transfer_id)
        self.assertEqual(case["status"], "cancelled")
        self.assertEqual(case["turns"][-1]["agent"], "system")
        self.assertIn("unavailable", case["turns"][-1]["summary"])
        self.assertEqual(len(self.laya.inputs), 1)
        self.assertEqual(case["turns"][-1]["decision"], "reverse")
        self.assertEqual(self.store.view("sender")["account"]["available"], 10000000)
        self.assertEqual(self.store.view("receiver", "rent")["account"]["available"], 0)

    def test_final_laya_choice_is_advisory(self):
        transfer_id, _ = self.store.transfer("canteen", 45000, "request", scenario="reported_account")
        orchestrator = self.orchestrator("settle", screen="clear")
        self.laya.results["screen"] = checkpoint_response("screen", "clear", probability=0.51)
        self.laya.results["final"] = checkpoint_response("final", "reverse", probability=0.61)
        self.process_payment(orchestrator)
        case = self.store.dialogue(transfer_id)
        self.assertEqual(case["status"], "settled")
        self.assertEqual((case["turns"][0]["assessment"]["raw_choice"], case["turns"][0]["decision"]),
                         ("clear", "hold"))
        self.assertEqual((case["turns"][-1]["assessment"]["raw_choice"], case["turns"][-1]["decision"]),
                         ("reverse", "settle"))
        self.assertIn("advisory", case["turns"][-1]["summary"])

    def test_panel_can_clear_a_recorded_warning_but_two_objections_cannot(self):
        for objectors, status in ((1, "settled"), (2, "cancelled")):
            with self.subTest(objectors=objectors):
                store = AutonomousStore(self.store.path.with_name(f"warning-{objectors}.sqlite3"), held_release_seconds=0)
                transfer_id, _ = store.transfer("canteen", 1000000, "request")
                orchestrator = self.orchestrator("settle")
                orchestrator.store = store
                for agent in SPECIALIST_GROUP[:objectors]:
                    orchestrator.providers[agent].reply = lambda choices: "reverse"
                self.process_payment(orchestrator)
                case = store.dialogue(transfer_id)
                self.assertEqual(case["status"], status)
                self.assertEqual(case["hold_reasons"], ["Amount far exceeds the usual payment"])
                if status == "settled":
                    self.assertIn("cleared this warning: Amount far exceeds the usual payment", case["turns"][-1]["summary"])

    def test_final_laya_outage_leaves_the_panel_decision_standing(self):
        for coordinator, status in (("settle", "settled"), ("reverse", "cancelled")):
            with self.subTest(coordinator=coordinator):
                transfer_id, _ = self.store.transfer("canteen", 45000, coordinator, scenario="reported_account")
                orchestrator = self.orchestrator("settle")
                orchestrator.providers[COORDINATOR].reply = lambda choices, vote=coordinator: vote
                self.laya.results["final"] = TimeoutError("Laya service did not answer")
                self.process_payment(orchestrator)
                self.assertEqual(self.store.dialogue(transfer_id)["status"], status)
                self.assertEqual(self.store.view("sender")["account"]["reserved"], 0)

    def test_release_block_checks_every_condition(self):
        transfer_id, _ = self.store.transfer("canteen", 45000, "request")
        case = self.store.dialogue(transfer_id)
        screen = {"stage": "screen", "agent": "laya", "decision": "hold", "assessment": {"risk_reasons": []}}

        def turns(*votes, screen=screen):
            return [screen, *({"stage": "review", "agent": agent, "decision": vote}
                              for agent, vote in zip(REVIEW_ORDER, votes))]

        approve = ["reverse", "settle", "settle", "uncertain", "reverse", "settle"]
        block = PaymentOrchestrator.release_block
        self.assertIsNone(block(case, turns(*approve)))
        self.assertIn("2 of 3 specialists", block(case, turns("reverse", "reverse", *["settle"] * 4)))
        for vote in ("reverse", "uncertain"):
            self.assertIn("Coordinator did not support", block(case, turns(*["settle"] * 5, vote)))
        self.assertIn("unavailable", block(case, turns(*["settle"] * 5, "unavailable")))
        self.assertIn("unavailable", block(case, turns(*["settle"] * 5)))
        self.assertIn("safety concern", block({**case, "safety_review": ["Reported"]}, turns(*approve)))
        flagged = {**screen, "assessment": {"risk_reasons": ["Burst"]}}
        self.assertIsNone(block({**case, "amount": 2_000_000}, turns(*approve, screen=flagged)))
        self.assertIn("above ₹20,000: Burst", block({**case, "amount": 2_000_001}, turns(*approve, screen=flagged)))
        self.assertIsNone(block({**case, "amount": 2_000_001}, turns(*approve)))

    def test_release_requires_support_from_the_completed_panel(self):
        transfer_id, _ = self.store.transfer("canteen", 4500000, "request")
        orchestrator = self.orchestrator("settle")
        for provider in orchestrator.providers.values():
            provider.reply = lambda choices: "uncertain"
        self.process_payment(orchestrator)
        case = self.store.dialogue(transfer_id)
        self.assertEqual(case["status"], "cancelled")
        final = case["turns"][-1]
        self.assertEqual(self.store.view("sender")["transfers"][0]["return_reason"], "review")
        self.assertEqual(final["decision"], "reverse")
        self.assertEqual(len(case["turns"]), len(REVIEW_ORDER) + 2)
        self.assertEqual(self.store.view("receiver", "canteen")["account"]["available"], 0)

    def test_laya_outage_keeps_the_rules_without_stopping_honest_payments(self):
        for index, failure in enumerate((
            TimeoutError("Laya service did not answer"), IncompleteRead(b'{"answer":', 30),
            dict(checkpoint_response("screen", "clear"), revision="wrong"),
            dict(checkpoint_response("screen", "clear"), usage={"truncated": True}),
            {**checkpoint_response("screen", "clear"), "answer": {"choice": "clear", "probabilities": {"clear": 10 ** 500, "hold": 0}}},
        )):
            with self.subTest(failure=str(failure)[:40]):
                store = AutonomousStore(self.store.path.with_name(f"outage-{index}.sqlite3"), held_release_seconds=0, model_screen_min_paise=0)
                orchestrator = self.orchestrator("settle", screen="clear")
                orchestrator.store = store
                self.laya.results["screen"] = failure
                routine, _ = store.transfer("canteen", 45000, "routine")
                orchestrator.run_next("screening")
                case = store.dialogue(routine)
                self.assertEqual((case["status"], case["turns"][0]["agent"]), ("settled", "system"))
                for key, amount, scenario in (("reported", 45000, "reported_account"), ("unusual", 4500000, "usual")):
                    risky, _ = store.transfer("canteen", amount, key, scenario=scenario)
                    orchestrator.run_next("screening")
                    self.assertEqual(store.dialogue(risky)["status"], "held")

    def test_laya_doubt_alone_does_not_hold_a_payment(self):
        reference, _ = self.store.transfer("canteen", 45000, "doubt")
        orchestrator = self.orchestrator("settle", screen="hold")
        orchestrator.run_next("screening")
        case = self.store.dialogue(reference)
        self.assertEqual((case["status"], case["turns"][0]["assessment"]["raw_choice"]), ("settled", "hold"))
        self.assertIn("No recorded fact supports holding", case["turns"][0]["summary"])
        self.assertTrue(all(not provider.inputs for provider in orchestrator.providers.values()))

    def test_two_specialist_objections_stop_the_review_early(self):
        transfer_id, _ = self.store.transfer("canteen", 45000, "two-objections", scenario="reported_account")
        orchestrator = self.orchestrator("settle")
        for agent in SPECIALIST_GROUP[1:]:
            orchestrator.providers[agent].reply = lambda choices: "reverse"
        self.process_payment(orchestrator)
        case = self.store.dialogue(transfer_id)
        self.assertEqual((case["status"], case["return_reason"]), ("cancelled", "insufficient_support"))
        self.assertEqual(case["turns"][-1]["assessment"]["objections"], 2)
        self.assertEqual(case["turns"][-1]["assessment"]["skipped_reviewers"], list(REVIEW_ORDER[3:]))
        self.assertEqual(self.store.view("receiver", "canteen")["account"]["available"], 0)

    def test_coordinator_can_release_over_one_objection_but_not_the_reverse(self):
        for coordinator, status in (("settle", "settled"), ("reverse", "cancelled")):
            with self.subTest(coordinator=coordinator):
                transfer_id, _ = self.store.transfer("canteen", 45000, coordinator, scenario="reported_account")
                orchestrator = self.orchestrator("settle")
                if coordinator == "settle":
                    orchestrator.providers[SPECIALIST_GROUP[0]].reply = lambda choices: "reverse"
                orchestrator.providers[COORDINATOR].reply = lambda choices, vote=coordinator: vote
                self.process_payment(orchestrator)
                self.assertEqual(self.store.dialogue(transfer_id)["status"], status)

    def test_each_specialist_sees_only_its_own_evidence(self):
        self.store.transfer("canteen", 45000, "scoped", scenario="reported_account")
        orchestrator = self.orchestrator("settle")
        self.process_payment(orchestrator)
        for agent, scope in FACT_SCOPE.items():
            sent = orchestrator.providers[agent].inputs[0]
            self.assertEqual((set(sent["case_facts"]), sent["prior_advisories"]), (set(scope), []))
        facts = orchestrator.providers["policy-explainer"].inputs[0]["case_facts"]
        self.assertEqual(facts["recipient_account"]["scam_reports_90d"], 3)
        final = orchestrator.providers[COORDINATOR].inputs[0]
        self.assertEqual(final["case_facts"], {"sender_reported_safety_concerns": []})
        self.assertEqual([turn["agent"] for turn in final["prior_advisories"]], list(REVIEW_ORDER[:-1]))

    def test_context_concerns_send_even_small_payments_to_review(self):
        for scenario, held in (("usual", False), ("new_device", True), ("reported_account", True), ("new_account", False)):
            with self.subTest(scenario=scenario):
                store = AutonomousStore(self.store.path.with_name(scenario + ".sqlite3"))
                reference, _ = store.transfer("canteen", 4000, "small", scenario=scenario)
                self.assertEqual(store.dialogue(reference)["status"], "screening" if held else "settled")
                with self.assertRaises(PaymentError):
                    store.transfer("canteen", 4000, "small", scenario="usual" if held else "new_device")
        with self.assertRaises(PaymentError):
            self.store.transfer("canteen", 4000, "unknown", scenario="made_up")
        # A new account matters only for a first payment. Laya cannot clear a concern by itself.
        reference, _ = self.store.transfer("rent", 45000, "first", scenario="new_account")
        turn = LayaDecisionEngine.validate(checkpoint_response("screen", "clear"), "screen", self.store.dialogue(reference))
        self.assertEqual((turn["decision"], turn["assessment"]["risk_reasons"]), ("hold", []))
        self.assertIn("within the last 30 days", turn["assessment"]["context_concerns"][0])

    def test_retry_keeps_the_original_context(self):
        reference, _ = self.store.transfer("canteen", 45000, "first", scenario="new_device")
        orchestrator = self.orchestrator("settle")
        orchestrator.providers[COORDINATOR].reply = lambda choices: "reverse"
        self.process_payment(orchestrator)
        retry, _ = self.store.retry_reversed(reference, "canteen", 45000, True, "sender")
        self.assertFalse(self.store.dialogue(retry)["context"]["device"]["recognised"])

    def test_warnings_alone_do_not_count_as_release_evidence(self):
        transfer, _ = self.store.transfer("canteen", 45000, "warnings-only", scenario="reported_account")
        orchestrator = self.orchestrator("settle")
        orchestrator.providers[COORDINATOR].evidence = ["screening_risk_reasons"]
        self.process_payment(orchestrator)
        case = self.store.dialogue(transfer)
        self.assertEqual(case["status"], "cancelled")
        review = next(turn for turn in case["turns"] if turn["agent"] == COORDINATOR)
        self.assertEqual((review["decision"], review["assessment"]["raw_choice"]), ("uncertain", "settle"))

    def test_unknown_citations_are_rejected(self):
        transfer, _ = self.store.transfer("canteen", 45000, "unknown-citation", scenario="reported_account")
        orchestrator = self.orchestrator("settle")
        orchestrator.providers[COORDINATOR].evidence = ["bank_confirmation"]
        self.process_payment(orchestrator)
        case = self.store.dialogue(transfer)
        self.assertEqual(case["status"], "cancelled")
        self.assertEqual(case["turns"][-2]["decision"], "unavailable")

    def test_outage_does_not_contact_remaining_reviewers_or_settle_on_retry(self):
        transfer, _ = self.store.transfer("canteen", 45000, "outage", scenario="reported_account")
        worker = self.orchestrator("settle")
        # The coordinator model is also the backup, so both must fail for an outage.
        for agent in (SPECIALIST_GROUP[0], COORDINATOR):
            worker.providers[agent].reply = lambda _: "invalid"
        self.process_payment(worker)
        retry, _ = self.store.retry_reversed(transfer, "canteen", 45000, True, "sender")
        self.process_payment(worker)
        self.assertEqual(self.store.dialogue(retry)["status"], "cancelled")
        self.assertEqual(self.store.dialogue(retry)["return_reason"], "unavailable")
        self.assertTrue(all(not worker.providers[agent].inputs for agent in REVIEW_ORDER[3:5]))
        self.assertEqual([body["stage"] for _, body in self.laya.inputs], ["screen", "screen"])
        self.assertEqual(self.store.view("sender")["account"]["reserved"], 0)
        self.assertEqual(self.store.view("receiver", "canteen")["account"]["available"], 0)

    def test_expiry_blocks_late_writes(self):
        transfer_id, _ = self.store.transfer("canteen", 1000000, "request")
        _, token = self.store.claim_run()
        with self.store.connection() as db:
            db.execute("UPDATE transfers SET expires_at=1 WHERE id=?", (transfer_id,))
        self.store.expire()
        late = self.orchestrator("settle").system_turn("screen", "clear", "Late decision")
        self.assertFalse(self.store.publish_turn(transfer_id, token, late))
        self.assertEqual(self.store.dialogue(transfer_id)["status"], "expired")
        self.assertEqual(self.store.view("sender")["account"]["reserved"], 0)

    def test_lease_reclaim_replays_recorded_turns_without_double_settlement(self):
        transfer_id, _ = self.store.transfer("canteen", 45000, "request")
        _, screening_token = self.store.claim_run("screening")
        orchestrator = self.orchestrator("settle")
        turn = {"stage": "screen", "agent": "laya", "model": MODEL, "audience": "Investigation Coordinator",
                "decision": "hold", "summary": "The payment needs review."}
        self.assertTrue(self.store.publish_turn(transfer_id, screening_token, turn))
        self.assertIsNone(self.store.claim_run("screening"))
        _, abandoned = self.store.claim_run("deliberating")
        first_review = {"stage": "review", "agent": COORDINATOR, "model": LIGHTNING, "audience": "Signal Analyst",
                        "decision": "settle", "summary": "The previous worker completed this review."}
        self.assertFalse(self.store.publish_turn(transfer_id, screening_token, first_review))
        self.assertTrue(self.store.publish_turn(transfer_id, abandoned, first_review))
        with self.store.connection() as db:
            db.execute("UPDATE payment_runs SET leased_until = 0")
        _, token = self.store.claim_run("deliberating")
        self.assertNotEqual(abandoned, token)
        self.assertFalse(self.store.publish_turn(transfer_id, abandoned, first_review))
        orchestrator.run(transfer_id, token)
        case = self.store.dialogue(transfer_id)
        self.assertEqual(case["status"], "settled")
        self.assertEqual(len(case["turns"]), len(REVIEW_ORDER) + 2)
        self.assertEqual(orchestrator.providers[COORDINATOR].inputs, [])
        self.assertEqual([body["stage"] for _, body in self.laya.inputs], ["final"])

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
