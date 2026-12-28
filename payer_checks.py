"""What the payer is told and asked before unusual money moves.

A person tricked into paying from their own phone produces ordinary-looking evidence. Only they know whether
someone is telling them to pay, so the app asks before the money is reserved.
"""
import json

from payments import PAYER, PaymentError
from rules import WARNING_FACTS, screening_context

FIRST_PAYMENT_PAISE = 200_000
# Indian UPI apps are widely reported to cap a changed phone or SIM at this amount for its first 24 hours.
NEW_DEVICE_LIMIT_PAISE = 500_000
NEW_DEVICE_SECONDS = 86400
ASLEEP_DAYS = 90  # Rare, and most such accounts were mules in independent data. See docs/MULE-DATA.md.


class ConfirmationNeeded(PaymentError):
    def __init__(self, needs, facts):
        super().__init__("Confirm this payment before any money moves.", 428)
        self.details = {"needs": needs, "facts": facts}


def payer_facts(evidence, amount):
    """Plain facts as codes, so each language can word them properly."""
    history, activity = evidence["sender_history"], evidence["recipient_activity"]
    context = evidence.get("context") or {}
    device, account = context.get("device", {}), context.get("recipient_account", {})
    warnings = {WARNING_FACTS.get(warning) for warning in screening_context({**evidence, "amount": amount})[2]}
    usual = history.get("recipient_median_paise") or history["median_paise"]
    first = history["first_payment_to_recipient"]
    facts = []
    if account.get("scam_reports_90d", 0):
        facts.append({"code": "reported", "count": account["scam_reports_90d"]})
    if account.get("shops_confirming_swapped_qr", 0) >= 2:
        facts.append({"code": "swapped_qr"})
    if account.get("asleep_days", 0) >= ASLEEP_DAYS:
        facts.append({"code": "asleep", "days": account["asleep_days"]})
    if device.get("recognised") is False:
        facts.append({"code": "new_device"})
    if usual and amount >= 3 * usual and amount >= 100_000:
        facts.append({"code": "large", "times": round(amount / usual), "usual": usual})
    if first and (amount >= FIRST_PAYMENT_PAISE or warnings or facts):
        facts.append({"code": "first_payment"})
    if "many_payments" in warnings:
        facts.append({"code": "many_payments"})
    if "busy_recipient" in warnings:
        facts.append({"code": "busy_recipient"})
    if first and account.get("age_days", 999) < 30 and any(fact["code"] != "new_device" for fact in facts):
        facts.append({"code": "new_account", "days": account["age_days"]})  # Useful to know, but never a reason to ask.
    return facts


def plural(count, one, many):
    return f"{count} {one if count == 1 else many}"


def bank_note(case):
    """The recorded facts as plain lines, danger first. No AI, so it cannot invent anything.

    Danger signs come from payer_facts, so the note always names what the rules noticed and nothing they ignored.
    """
    history, activity = case["sender_history"], case["recipient_activity"]
    context = case.get("context") or {}
    device, account = context.get("device", {}), context.get("recipient_account", {})
    noticed = {fact["code"]: fact for fact in payer_facts(case, case["amount"])}
    usual, earlier, age = history.get("recipient_median_paise") or history["median_paise"], history.get("recipient_prior_payments") or 0, account.get("age_days")
    amount = f"the amount is {case['amount'] / usual:.1f} times the usual ₹{usual / 100:,.0f}" if usual else ""
    danger = ["the sender reported a safety concern"] if case.get("safety_review") else []
    wording = {
        "swapped_qr": lambda: f"{account['shops_confirming_swapped_qr']} shops found this account's QR code pasted over their own",
        "reported": lambda: f"{plural(account['scam_reports_90d'], 'person', 'people')} reported the recipient as a scam in the last 90 days",
        "asleep": lambda: f"the recipient account was unused for {account['asleep_days']} days and has just become active",
        "new_device": lambda: "the sender's phone was never used before",
        "large": lambda: amount,
        "many_payments": lambda: f"the sender made {plural(history['recent_payments_10m'], 'other payment', 'other payments')} in the last 10 minutes, "
                                 f"₹{history['recent_amount_paise_10m'] / 100:,.0f} in total",
        "busy_recipient": lambda: f"{activity.get('distinct_senders_30m', activity['distinct_senders'])} different people paid the recipient in the last 30 minutes",
        "first_payment": lambda: "the sender has never paid this person before",
    }
    danger += [say() for code, say in wording.items() if code in noticed]
    normal, neutral = [], []
    if age is not None:
        (neutral if age < 30 else normal).append(f"the recipient account is {plural(age, 'day', 'days')} old" if age < 730 else f"the recipient account is {age // 365} years old")
    if device.get("recognised"):
        normal.append("the sender's phone is known")
    if usual and "large" not in noticed:
        (normal if case["amount"] < 3 * usual else neutral).append(amount)
    if earlier:
        normal.append(f"the sender paid this person {plural(earlier, 'time', 'times')} before")
    elif "first_payment" not in noticed:
        neutral.append("the sender has never paid this person before")
    return [f"{label}: {'; '.join(items)}." for label, items in (("Danger signs", danger), ("Looks normal", normal), ("Not a sign by itself", neutral)) if items]


def confirm(db, evidence, amount, now, answers, device_confirmed):
    """Ask before reserving money. `answers` is None for internal callers, which skip the questions."""
    facts = payer_facts(evidence, amount)
    evidence["facts"] = facts
    new_device = (evidence.get("context") or {}).get("device", {}).get("recognised") is False
    if answers is not None:
        needs = []
        if new_device and not device_confirmed:
            needs.append("password")
        if any(fact["code"] != "new_device" for fact in facts) and answers.get("own_choice") is not True:
            needs.append("own_choice")
        if new_device:
            check_new_device_limit(db, amount, now)
        if needs:
            raise ConfirmationNeeded(needs, facts)
        evidence["sender_check"] = {"own_choice": answers.get("own_choice") is True, "device_confirmed": bool(new_device and device_confirmed)}
    elif evidence.get("sender_check", {}).get("device_confirmed"):
        check_new_device_limit(db, amount, now)


def check_new_device_limit(db, amount, now):
    spent = sum(row["amount"] for row in db.execute(
        "SELECT amount, evidence FROM transfers WHERE payer = ? AND created_at > ? AND status IN ('held', 'settled')",
        (PAYER, now - NEW_DEVICE_SECONDS)) if json.loads(row["evidence"]).get("sender_check", {}).get("device_confirmed"))
    if spent + amount > NEW_DEVICE_LIMIT_PAISE:
        left = max(0, NEW_DEVICE_LIMIT_PAISE - spent) / 100
        raise PaymentError(f"A new phone can send up to ₹5,000 in its first 24 hours. You can still send ₹{left:,.0f}. "
                           "Use your usual phone for more. No money was sent.", 409)

