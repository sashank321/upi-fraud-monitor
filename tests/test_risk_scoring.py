import json
from math import nextafter
import unittest
from unittest.mock import patch

from laya_decisions import LayaDecisionEngine, MODEL, REVISION, SCREENING_POLICY
from risk_scoring import estimate, load_model, supported


def sample():
    return {"amount": 45000, "safety_review": [],
            "recipient_activity": {"distinct_senders": 10, "distinct_senders_30m": 1},
            "sender_history": {"median_paise": 48500, "recipient_median_paise": None,
                               "first_payment_to_recipient": True, "prior_payments": 7, "recent_payments_10m": 0,
                               "recent_amount_paise_10m": 0, "recent_amount_to_recipient_paise_10m": 0}}


def screen(case, **extra):
    answer = {"choice": "clear", "probabilities": {"hold": .2, "clear": .8}, **extra}
    return LayaDecisionEngine.validate({"model": MODEL, "revision": REVISION, "answer": answer}, "screen", case)


class ScreeningRiskTest(unittest.TestCase):
    def test_clear_thresholds_at_and_just_below_each_cutoff(self):
        routine = sample()
        routine["sender_history"].update(first_payment_to_recipient=False, recipient_prior_payments=5,
                                         recipient_median_paise=48500)
        quiet_first = {**sample(), "amount": 30000}
        for case, cutoff in ((routine, .55), (quiet_first, .60), (sample(), .70)):
            with self.subTest(cutoff=cutoff):
                def decide(p):
                    return screen(case, probabilities={"clear": p, "hold": 1 - p})
                below, at = decide(nextafter(cutoff, 0)), decide(cutoff)
                self.assertEqual((below["decision"], at["decision"]), ("hold", "clear"))
                self.assertEqual(below["assessment"]["risk"], at["assessment"]["risk"])
                self.assertIn("probability", at["assessment"]["risk"])

    def test_equal_totals_with_different_session_sizes(self):
        case = sample()
        history = case["sender_history"]
        history.update(first_payment_to_recipient=False, recipient_median_paise=48500,
                       recent_amount_paise_10m=135000, recent_payments_10m=3)
        large = estimate(case, REVISION, SCREENING_POLICY)["probability"]
        history["recent_payments_10m"] = 8
        small = estimate(case, REVISION, SCREENING_POLICY)["probability"]
        self.assertLess(small, large)

    def test_corrupt_packaged_model_does_not_interrupt_screening(self):
        model = load_model()
        self.addCleanup(load_model.cache_clear)
        for damaged in ("{", "null", json.dumps({**model, "weights": [-1] * 4}),
                        json.dumps({**model, "support": {**model["support"], "scale": [0] * 4}})):
            load_model.cache_clear()
            with patch("risk_scoring.ARTIFACT") as artifact:
                artifact.read_text.return_value = damaged
                result = screen(sample())
                self.assertEqual(result["decision"], "clear")
                self.assertEqual(result["assessment"]["risk"], {"unavailable": "model"})

    def test_direction_and_target(self):
        case = sample()
        baseline = estimate(case, REVISION, SCREENING_POLICY)["probability"]
        self.assertTrue(0 < baseline < 1)
        other = screen(case, choice="hold", probabilities={"hold": .95, "clear": .05})
        self.assertEqual(other["assessment"]["risk"]["probability"], baseline)
        case["recipient_activity"]["distinct_senders_30m"] = 6
        self.assertGreater(estimate(case, REVISION, SCREENING_POLICY)["probability"], baseline)
        turn = screen(case)
        self.assertEqual(turn["decision"], "hold")
        self.assertEqual(turn["assessment"]["probabilities"]["clear"], .8)
        self.assertEqual(turn["assessment"]["risk"]["target"], "synthetic_risk")

    def test_no_extrapolation_or_unbound_estimates(self):
        case = sample()
        for amount in (load_model()["amount_min"] - 1, load_model()["amount_max"] + 1):
            result = screen({**case, "amount": amount})
            self.assertEqual(result["assessment"]["risk"], {"unavailable": "amount"})
        for flag in ("abstain", "unbound"):
            turn = screen(case, **{flag: True})
            self.assertEqual(turn["decision"], "hold")
            self.assertEqual(turn["assessment"]["risk"], {"unavailable": "abstained"})
        case["sender_history"]["prior_payments"] = 1
        self.assertEqual(screen(case)["assessment"]["risk"], {"unavailable": "history"})

    def test_unfamiliar_activity_withholds_probability_but_keeps_the_decision(self):
        case = sample()
        case["sender_history"].update(recent_payments_10m=25, recent_amount_paise_10m=3000000)
        turn = screen(case)
        self.assertEqual(turn["decision"], "hold")
        self.assertEqual(turn["assessment"]["risk"]["unavailable"], "unfamiliar")
        self.assertNotIn("probability", turn["assessment"]["risk"])

    def test_five_nearby_cases_are_required(self):
        support = {"scale": [1] * 4, "radius": 1, "points": [[0, 0, 0, 0]] * 4}
        values = (1, 0, 0, 0)
        self.assertFalse(supported(support, values, 0))
        support["points"].append([0, 0, 0, 0])
        self.assertTrue(supported(support, values, 0))
        self.assertFalse(supported(support, values, 1))

    def test_inconsistent_activity_is_not_scored(self):
        case = sample()
        for bad in (float("nan"), -1, True):
            self.assertNotIn("probability", estimate({**case, "amount": bad}, REVISION, SCREENING_POLICY))
        case["sender_history"]["recent_amount_paise_10m"] = 30000
        self.assertNotIn("probability", estimate(case, REVISION, SCREENING_POLICY))

    def test_missing_or_wrong_model_leaves_policy_intact(self):
        case = sample()
        self.assertEqual(estimate(case, "other", SCREENING_POLICY), {"unavailable": "model"})
        self.assertEqual(estimate(case, REVISION, "other"), {"unavailable": "model"})
        with patch("risk_scoring.load_model", return_value=None):
            self.assertEqual(screen(case)["decision"], "clear")
            case["recipient_activity"]["distinct_senders_30m"] = 6
            self.assertEqual(screen(case)["decision"], "hold")
            self.assertEqual(screen(case)["assessment"]["risk"], {"unavailable": "model"})

    def test_score_cannot_change_a_payment_or_overrule_safety(self):
        case = sample()
        with patch("laya_decisions.estimate", return_value={"probability": 1}):
            self.assertEqual(screen(case)["decision"], "clear")
        with patch("laya_decisions.estimate", return_value={"probability": 0}):
            self.assertEqual(screen({**case, "safety_review": ["Reported"]})["decision"], "hold")
        result = {"model": MODEL, "revision": REVISION,
                  "answer": {"choice": "settle", "probabilities": {"settle": .99, "reverse": .01}}}
        self.assertNotIn("risk", LayaDecisionEngine.validate(result, "final", case)["assessment"])

    def test_training_only_metadata_cannot_affect_risk(self):
        case = sample()
        expected = screen(case)["assessment"]["risk"]
        case.update(cohort="label", risk=True, status="cancelled", reviewer_votes=["reverse"], id="sample")
        self.assertEqual(screen(case)["assessment"]["risk"], expected)
