"""The fixed rules that decide every payment. No AI model, network or database is used here."""

LOW_EXPOSURE_PAISE = 250000
SMALL_FIRST_PAYMENT_PAISE = 30000
# A confirmed unusual payment above this amount waits before credit.
WAIT_ABOVE_PAISE = 2_000_000
SCREENING_POLICY = "activity-v2"

SMALL_THEN_LARGE = "A small recent attempt to this recipient was followed by an unusually large payment"
LARGE_FIRST_PAYMENT = "Large first payment to this recipient"
FAR_ABOVE_USUAL = "Amount far exceeds the usual payment"
PAYER_BURST = "Unfamiliar recipient has a recent burst of incoming payments concentrated in 30 minutes"
RAPID_PAYMENTS = "Unusually rapid sender payment activity"
MANY_RECIPIENTS = "Unusually high spending across several recipients in 10 minutes"
ADDS_UP = "Recent payments to this recipient add up to an unusual amount"
# The payer is asked about every warning, using the fact with this code.
WARNING_FACTS = {
    SMALL_THEN_LARGE: "large",
    LARGE_FIRST_PAYMENT: "first_payment",
    FAR_ABOVE_USUAL: "large",
    PAYER_BURST: "busy_recipient",
    RAPID_PAYMENTS: "many_payments",
    MANY_RECIPIENTS: "many_payments",
    ADDS_UP: "many_payments",
}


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
        reasons.append(SMALL_THEN_LARGE)
    if amount >= 500000 and first_payment:
        reasons.append(LARGE_FIRST_PAYMENT)
    if typical and ((amount >= 500000 and amount >= 3 * typical)
                    or (amount >= 100000 and amount >= 5 * typical)):
        reasons.append(FAR_ABOVE_USUAL)
    if incoming_burst(case):
        reasons.append(PAYER_BURST)
    recipients = history.get("recent_distinct_recipients_10m")
    if recipients is not None and not recent_recipient_payments:
        recipients += 1  # Include the current destination once.
    if recent_payments >= 12 or (recent_payments >= 5 and recent_volume >= max(250000, 6 * (sender_median or 0))):
        reasons.append(RAPID_PAYMENTS)
    elif (recent_payments >= 4 and recipients is not None and recipients >= 3 and sender_median
          and history["prior_payments"] >= 3 and recent_volume >= max(200000, 6 * sender_median)):
        reasons.append(MANY_RECIPIENTS)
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
        reasons.append(ADDS_UP)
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
    # A new account is not a danger sign. In independent data it was no likelier to be a mule. See docs/MULE-DATA.md.
    return concerns


def recorded_warnings(case, turns):
    """Preserve the warnings stored at screening when a case resumes after a policy change."""
    screen = next((t.get("assessment", {}) for t in turns if t["stage"] == "screen"), {})
    return screen["risk_reasons"] if "risk_reasons" in screen else screening_context(case)[2]


def decide(case):
    """Fixed rules and the payer's own answer decide."""
    warnings, concerns = screening_context(case)[2], context_concerns(case)
    assessment = {"screening_policy": SCREENING_POLICY, "risk_reasons": warnings, "context_concerns": concerns}
    if case.get("safety_review"):
        decision, summary = "reverse", "Returned because the sender reported a safety concern."
    elif concerns:
        decision, summary = "reverse", "Fixed rules returned this payment: " + "; ".join(concerns) + "."
        assessment["return_reason"] = "rules"
    elif warnings and not (case.get("sender_check") or {}).get("own_choice"):
        decision, summary = "reverse", "Returned because the sender did not confirm an unusual payment: " + "; ".join(warnings) + "."
        assessment["return_reason"] = "unconfirmed"
    elif warnings:
        decision, summary = "clear", "The sender saw why this payment is unusual and confirmed it was their own choice: " + "; ".join(warnings) + "."
        assessment["cooling_off"] = case["amount"] > WAIT_ABOVE_PAISE
    else:
        decision, summary = "clear", "Fixed rules found nothing unusual."
    return {"agent": "rules", "stage": "screen", "model": None, "audience": "Ledger", "decision": decision, "summary": summary, "assessment": assessment}
