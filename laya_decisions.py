"""Typed decisions from the actual self-hosted Laya checkpoint."""

from dataclasses import dataclass
from http.client import HTTPException
import json
import math
import os
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

from risk_scoring import estimate

MODEL = "convaiinnovations/laya"
REVISION = "e333cb7c823cd1787276228260f56d02fbf5180b"
ROUTINE_CLEAR_MIN = .55
QUIET_FIRST_CLEAR_MIN = .60
DEFAULT_CHOICE_MIN = .70
SHADOW_POLICY = "fixed-confidence-v1"
SHADOW_CLEAR_MIN = .70
LOW_EXPOSURE_PAISE = 250000
SMALL_FIRST_PAYMENT_PAISE = 30000
SCREENING_POLICY = "activity-v2"
NEW_ACCOUNT_DAYS = 30
# A new shopkeeper has a new account. Refusing every first payment would shut them out, so small ones pass after the payer is asked.
SMALL_NEW_ACCOUNT_PAISE = 20_000


def incoming_burst(case):
    activity = case["recipient_activity"]
    total = activity["distinct_senders"]
    recent = activity.get("distinct_senders_30m", total)
    # Require a minimum number of payers as well as concentration.
    return case["sender_history"]["first_payment_to_recipient"] and recent >= 4 and 5 * recent >= 2 * total


def screening_context(case):
    history = case["sender_history"]
    amount = case["amount"]
    recipient_median = history.get("recipient_median_paise")
    sender_median = history.get("median_paise")
    typical = recipient_median or sender_median
    first_payment = history["first_payment_to_recipient"]
    activity = case["recipient_activity"]
    distinct_senders = activity["distinct_senders"]
    recent_senders = activity.get("distinct_senders_30m", distinct_senders)
    recent_payments = history.get("recent_payments_10m", 0)
    recent_volume = history.get("recent_amount_paise_10m", 0) + amount
    largest_payment = max(amount, history.get("largest_recent_payment_paise", 0))
    # A single dominant debit has its own amount checks. Measure the remaining volume for burst evidence.
    if 5 * largest_payment > 3 * recent_volume:
        recent_volume -= largest_payment
    recent_recipient_payments = history.get("recent_payments_to_recipient_10m", 0)
    recent_recipient_volume = history.get("recent_amount_to_recipient_paise_10m", 0) + amount
    reasons = list(case.get("safety_review", []))
    smallest_recent = history.get("smallest_recent_payment_to_recipient_paise")
    if (typical and smallest_recent and 4 * smallest_recent <= typical
            and amount >= max(100000, 3 * typical, 20 * smallest_recent)):
        reasons.append("A small recent attempt to this recipient was followed by an unusually large payment")
    if amount >= 500000 and first_payment:
        reasons.append("Large first payment to this recipient")
    if typical and ((amount >= 500000 and amount >= 3 * typical)
                    or (amount >= 100000 and amount >= 5 * typical)):
        reasons.append("Amount far exceeds the usual payment")
    if incoming_burst(case):
        reasons.append("Unfamiliar recipient has a recent burst of incoming payments concentrated in 30 minutes")
    recipients = history.get("recent_distinct_recipients_10m")
    if recipients is not None and not recent_recipient_payments:
        recipients += 1  # Include the current destination once.
    if recent_payments >= 12 or (recent_payments >= 5 and recent_volume >= max(250000, 6 * (sender_median or 0))):
        reasons.append("Unusually rapid sender payment activity")
    elif (recent_payments >= 4 and recipients is not None and recipients >= 3 and sender_median
          and history["prior_payments"] >= 3 and recent_volume >= max(200000, 6 * sender_median)):
        reasons.append("Unusually high spending across several recipients in 10 minutes")
    repeated_elevated = (recipient_median and smallest_recent and
                         2 * min(amount, smallest_recent) >= 3 * recipient_median and
                         recent_recipient_volume >= max(150000, 5 * recipient_median))
    # Catch a cluster where every payment is above the recipient baseline but
    # one smaller payment keeps the old minimum-amount check from firing.
    elevated_average = (recipient_median and smallest_recent and history.get("recipient_prior_payments", 0) >= 3
                        and min(smallest_recent, amount) > recipient_median
                        and recent_recipient_volume >= 150000
                        and 2 * recent_recipient_volume >= 3 * (recent_recipient_payments + 1) * recipient_median)
    if recent_recipient_payments >= 2 and (repeated_elevated or elevated_average
                                          or recent_recipient_volume >= max(250000, 5 * (typical or 0))):
        reasons.append("Recent payments to this recipient add up to an unusual amount")
    fits_range = recipient_median is not None and (
        4 * amount <= 9 * recipient_median if amount <= LOW_EXPOSURE_PAISE
        else 3 * recipient_median <= 4 * amount <= 5 * recipient_median
    )
    routine = not reasons and not first_payment and history.get("recipient_prior_payments", 0) >= 3 and fits_range
    steady_incoming = distinct_senders >= 8 and 4 * recent_senders <= distinct_senders
    quiet_first = (not reasons and first_payment and history["prior_payments"] >= 3 and sender_median is not None
                   and amount <= SMALL_FIRST_PAYMENT_PAISE and amount < sender_median
                   and recent_payments == 0 and (recent_senders <= 1 or steady_incoming))
    return routine, quiet_first, reasons


def context_concerns(case):
    """Facts that return a payment. The payer's own answer cannot clear them."""
    context = case.get("context") or {}
    device, account = context.get("device", {}), context.get("recipient_account", {})
    concerns = []
    if device.get("recognised") is False and not (case.get("sender_check") or {}).get("device_confirmed"):
        concerns.append("The payment came from a device this sender has not used before")
    if account.get("scam_reports_90d", 0):
        concerns.append("Other people recently reported this recipient account")
    if account.get("shops_confirming_swapped_qr", 0) >= 2:
        concerns.append("Several shops found this account's QR code in place of their own")
    if (account.get("age_days", NEW_ACCOUNT_DAYS) < NEW_ACCOUNT_DAYS and case["sender_history"]["first_payment_to_recipient"]
            and case["amount"] > SMALL_NEW_ACCOUNT_PAISE):
        concerns.append("First payment to a recipient account opened within the last 30 days")
    return concerns


def recorded_warnings(case, turns):
    """Preserve the warnings stored at screening when a case resumes after a policy change."""
    screen = next((t.get("assessment", {}) for t in turns if t["stage"] == "screen"), {})
    return screen["risk_reasons"] if "risk_reasons" in screen else screening_context(case)[2]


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
    def evidence(case, turns, stage):
        history = case["sender_history"]
        if stage == "screen":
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
        recipient_median = history.get("recipient_median_paise")
        typical = recipient_median or history["median_paise"]
        if typical:
            ratio = case["amount"] / typical
            if ratio >= 5:
                comparison = "far above the usual amount"
            elif ratio > 1.5:
                comparison = "above the usual amount"
            elif ratio < .5:
                comparison = "below the usual amount"
            else:
                comparison = "close to the usual amount"
            baseline = "typical for this recipient" if recipient_median else "typical for the sender"
            amount = (f"The payment is {comparison}: {case['amount'] / 100:,.2f} rupees "
                      f"compared with {typical / 100:,.2f} rupees {baseline} ({ratio:.2f} times as much).")
        else:
            amount = f"The payment is {case['amount'] / 100:,.2f} rupees. The sender has no prior payment history."
        familiarity = ("This is the first payment to this unfamiliar recipient."
                       if history["first_payment_to_recipient"] else "The recipient is familiar.")
        activity = case["recipient_activity"]
        senders = activity["distinct_senders"]
        recent_senders = activity.get("distinct_senders_30m", senders)
        inbound = (f" {recent_senders} of those distinct senders paid in the last 30 minutes."
                   if recent_senders else "")
        state = (
            f"{amount} {familiarity} Recipient: {case['recipient']}. "
            f"The sender has {history['prior_payments']} prior payments. "
            f"The recipient received payments from {senders} distinct senders in the prior {activity['window_hours']} hours. {inbound}"
        )
        if stage == "final":
            windows = activity.get("same_half_hour_previous_7_days")
            if windows is not None:
                state += (f" Distinct payers in this same half hour on each of the last seven days, "
                          f"most recent first: {windows}. Zero means no recorded activity. "
                          "Recurring traffic does not verify this debit.")
            if case.get("safety_review"):
                state += " Sender-reported safety concerns: " + " ".join(case["safety_review"])
            recent_payments = history.get("recent_payments_10m", 0)
            recent_volume = history.get("recent_amount_paise_10m", 0)
            state += (f" In the preceding 10 minutes the sender made {recent_payments} other attempts "
                      f"totaling {recent_volume / 100:,.2f} rupees.")
            reasons = recorded_warnings(case, turns)
            if reasons:
                state += " Recorded screening signals: " + "; ".join(reasons) + "."
            else:
                state += " Screening recorded no material rule-based warning. A hold alone is not evidence of fraud."
            reviews = [turn for turn in turns if turn["stage"] == "review"]
            votes = [turn["decision"] for turn in reviews]
            state += (f"\nOf {len(reviews)} reviewers, {votes.count('settle')} support release, "
                      f"{votes.count('reverse')} recommend reversing, {votes.count('uncertain')} need more evidence, "
                      f"and {votes.count('unavailable')} were unavailable. "
                      "These are reviewer recommendations for the observed evidence.\n")
            for turn in reviews:
                cited = turn.get("assessment", {}).get("evidence", [])
                state += f"\n{turn['agent']}: {turn['decision']}. Evidence categories: {', '.join(cited) or 'none'}."
        return state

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

    def decide(self, stage, case, turns, timeout):
        body = json.dumps({"stage": stage, "state": self.evidence(case, turns, stage)}).encode()
        request = Request(self.base_url + "/v1/decision", data=body,
                          headers={"Content-Type": "application/json"}, method="POST")
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(64001)
        if len(raw) > 64000:
            raise ValueError("Oversized decision response")
        return self.validate(json.loads(raw), stage, case)

    @staticmethod
    def validate(result, stage, case=None):
        if result.get("model") != MODEL or result.get("revision") != REVISION:
            raise ValueError("Unexpected Laya checkpoint identity")
        answer = result["answer"]
        choices = ("clear", "hold") if stage == "screen" else ("settle", "reverse")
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
        routine, quiet_first, reasons = screening_context(case) if stage == "screen" and case else (False, False, [])
        minimum = DEFAULT_CHOICE_MIN
        if routine and case["amount"] <= LOW_EXPOSURE_PAISE:
            minimum = ROUTINE_CLEAR_MIN
        elif quiet_first:
            minimum = QUIET_FIRST_CLEAR_MIN
        abstained = bool(answer.get("abstain") or answer.get("unbound"))
        # The final choice is advisory. PaymentOrchestrator applies the release rule.
        if stage == "screen" and (abstained or confidence < minimum):
            decision = "hold"
        concerns = context_concerns(case) if stage == "screen" and case else []
        summary = f"Laya selected {choice} ({confidence:.1%} confidence in that choice)."
        if decision != choice:
            summary += f" Confidence safeguard applied: {decision}."
        if stage == "final" and case and case.get("safety_review"):
            decision = "reverse"
            reasons = case["safety_review"]
            summary += " Payment safety policy returned the reservation: " + " ".join(reasons)
        elif reasons:
            decision = "hold"
            summary += " Rule warnings: " + "; ".join(reasons + concerns) + "."
        elif concerns:
            decision = "hold"
            summary += " Rule warnings: " + "; ".join(concerns) + "."
        elif routine and decision == "clear":
            summary += " The amount fits this recipient’s established payment range and recent activity is ordinary."
        elif quiet_first and decision == "clear":
            summary += " This small first payment is below the sender’s usual amount and recent activity is quiet."
        assessment = {"checkpoint_revision": REVISION, "raw_choice": choice, "probabilities": probabilities,
                      "choice_minimum": minimum if stage == "screen" else None, "routine_history": routine, "quiet_first_payment": quiet_first,
                      "risk_reasons": reasons, "usage": result.get("usage", {})}
        if stage == "screen" and case:
            assessment["screening_policy"] = SCREENING_POLICY
            assessment["context_concerns"] = concerns
            assessment["risk"] = ({"unavailable": "abstained"} if abstained else
                                  estimate(case, REVISION, SCREENING_POLICY))
            # This is observational metadata. The ledger receives the original decision above.
            shadow_clear = choice == "clear" and not (abstained or reasons) and confidence >= SHADOW_CLEAR_MIN
            assessment["shadow"] = {"policy": SHADOW_POLICY, "decision": "clear" if shadow_clear else "hold",
                                    "clear_probability": probabilities["clear"], "minimum_to_clear": SHADOW_CLEAR_MIN}
        return {"agent": "laya", "stage": stage, "model": MODEL, "decision": decision,
                "summary": summary, "assessment": assessment}
