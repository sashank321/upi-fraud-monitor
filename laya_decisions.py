"""Typed decisions from the actual self-hosted Laya checkpoint."""

from dataclasses import dataclass
from http.client import HTTPException
import json
import math
import os
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

from risk_scoring import estimate
from rules import LOW_EXPOSURE_PAISE, SCREENING_POLICY, context_concerns, screening_context

MODEL = "convaiinnovations/laya"
REVISION = "e333cb7c823cd1787276228260f56d02fbf5180b"
ROUTINE_CLEAR_MIN = .55
QUIET_FIRST_CLEAR_MIN = .60
DEFAULT_CHOICE_MIN = .70
SHADOW_POLICY = "fixed-confidence-v1"
SHADOW_CLEAR_MIN = .70


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(frozen=True)
class LayaDecisionEngine:
    base_url: str = "http://127.0.0.1:8090"
    model: str = MODEL

    @classmethod
    def from_environment(cls):
        url = os.getenv("UPI_LAYA_URL", "http://127.0.0.1:8090").rstrip("/")
        parsed = urlsplit(url)
        if (parsed.scheme != "http" or parsed.hostname not in {"laya", "127.0.0.1", "localhost"}
                or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment
                or parsed.port != 8090):
            raise ValueError("UPI_LAYA_URL must identify the private local Laya service on port 8090.")
        return cls(url)

    @staticmethod
    def evidence(case):
        history = case["sender_history"]
        routine, quiet_first, reasons = screening_context(case)
        amount = case["amount"] / 100
        typical = history.get("recipient_median_paise") or history["median_paise"]
        recent = history.get("recent_payments_10m", 0)
        incoming = case["recipient_activity"]
        senders = incoming["distinct_senders"]
        recent_senders = incoming.get("distinct_senders_30m", senders)
        if routine:
            if case["amount"] > LOW_EXPOSURE_PAISE:
                difference = max(1, math.ceil(100 * abs(case["amount"] - typical) / typical))
                return ("A routine repeat payment to a recipient with established payment history. "
                        f"Its amount is consistent with and within {difference}% of previous typical payments "
                        "to the same recipient. Activity is quiet and consistent with prior behaviour.")
            if recent >= 4:
                return ("A routine small purchase to a familiar recipient. Several other small transfers "
                        "occurred recently, but their combined value is within the sender's usual spending range. "
                        "There is no unusual volume or new recipient.")
            return (f"This is a routine-sized payment to a familiar recipient within the established spending range. "
                    f"Amount: {amount:,.2f} rupees; the typical amount to this recipient is {typical / 100:,.2f} rupees. "
                    f"There are {history['recipient_prior_payments']} prior payments to this recipient. "
                    f"Recent activity is ordinary: {recent} other sender payments in 10 minutes "
                    "and no transaction pattern that changes the established spending range.")
        if quiet_first:
            return ("The sender is making a low-value first payment to a new recipient. "
                    "It is below the sender's typical amount. There have been no other recent payments "
                    "and no surge of incoming payments to this recipient.")
        familiarity = ("first payment to this recipient" if history["first_payment_to_recipient"]
                       else "payment to a familiar recipient")
        baseline = (f"The typical payment is {typical / 100:,.2f} rupees."
                    if typical else "No amount history is available.")
        flags = ". ".join(reasons) + "." if reasons else "No material rule-based warning was found."
        return (f"This is a {familiarity}. Amount: {amount:,.2f} rupees. {baseline} "
                f"Recent activity: {recent} other sender payments in 10 minutes and "
                f"{recent_senders} of {senders} distinct senders to this recipient in the last 30 minutes. {flags}")

    def ready(self):
        try:
            opener = build_opener(ProxyHandler({}), NoRedirect())
            with opener.open(self.base_url + "/health", timeout=1) as response:
                result = json.loads(response.read(513))
            return (isinstance(result, dict) and result.get("status") == "ok"
                    and result.get("engine") == "laya" and result.get("model") == self.model
                    and result.get("revision") == REVISION)
        except (OSError, HTTPException, ValueError):
            return False

    def decide(self, case, timeout):
        body = json.dumps({"stage": "screen", "state": self.evidence(case)}).encode()
        request = Request(self.base_url + "/v1/decision", data=body,
                          headers={"Content-Type": "application/json"}, method="POST")
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(64001)
        if len(raw) > 64000:
            raise ValueError("Oversized decision response")
        return self.validate(json.loads(raw), case)

    @staticmethod
    def validate(result, case):
        if result.get("model") != MODEL or result.get("revision") != REVISION:
            raise ValueError("Unexpected Laya checkpoint identity")
        answer = result["answer"]
        choices = ("clear", "hold")
        choice, probabilities = answer["choice"], answer["probabilities"]
        if choice not in choices or set(probabilities) != set(choices):
            raise ValueError("Invalid typed decision")
        if any(type(p) not in (int, float) or not 0 <= p <= 1 for p in probabilities.values()):
            raise ValueError("Invalid decision probabilities")
        if abs(sum(probabilities.values()) - 1) > .01 or probabilities[choice] != max(probabilities.values()):
            raise ValueError("Inconsistent decision probabilities")
        if result.get("usage", {}).get("truncated"):
            raise ValueError("Decision evidence was truncated")
        confidence = probabilities[choice]
        decision = choice
        routine, quiet_first, reasons = screening_context(case)
        minimum = DEFAULT_CHOICE_MIN
        if routine and case["amount"] <= LOW_EXPOSURE_PAISE:
            minimum = ROUTINE_CLEAR_MIN
        elif quiet_first:
            minimum = QUIET_FIRST_CLEAR_MIN
        abstained = bool(answer.get("abstain") or answer.get("unbound"))
        if abstained or confidence < minimum:
            decision = "hold"
        concerns = context_concerns(case)
        summary = f"Laya selected {choice} ({confidence:.1%} confidence in that choice)."
        if decision != choice:
            summary += f" Confidence safeguard applied: {decision}."
        if reasons or concerns:
            decision = "hold"
            summary += " Rule warnings: " + "; ".join(reasons + concerns) + "."
        elif routine and decision == "clear":
            summary += " The amount fits this recipient’s established payment range and recent activity is ordinary."
        elif quiet_first and decision == "clear":
            summary += " This small first payment is below the sender’s usual amount and recent activity is quiet."
        # This is observational metadata. It never reaches the ledger.
        shadow_clear = choice == "clear" and not (abstained or reasons) and confidence >= SHADOW_CLEAR_MIN
        assessment = {"checkpoint_revision": REVISION, "raw_choice": choice, "probabilities": probabilities,
                      "choice_minimum": minimum, "routine_history": routine, "quiet_first_payment": quiet_first,
                      "risk_reasons": reasons, "context_concerns": concerns, "screening_policy": SCREENING_POLICY, "usage": result.get("usage", {}),
                      "risk": {"unavailable": "abstained"} if abstained else estimate(case, REVISION, SCREENING_POLICY),
                      "shadow": {"policy": SHADOW_POLICY, "decision": "clear" if shadow_clear else "hold",
                                 "clear_probability": probabilities["clear"], "minimum_to_clear": SHADOW_CLEAR_MIN}}
        return {"agent": "laya", "stage": "screen", "model": MODEL, "decision": decision,
                "summary": summary, "assessment": assessment}
