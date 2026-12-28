"""What the payer is told and asked before unusual money moves.

A person tricked into paying from their own phone produces ordinary-looking evidence. Only they know whether
someone is telling them to pay, so the app asks before the money is reserved.
"""
import json

from laya_decisions import screening_context
from payments import PAYER, PaymentError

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
    warnings = screening_context({**evidence, "amount": amount})[2]
    usual = history["recipient_median_paise"] or history["median_paise"]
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
    if any("rapid" in text or "several recipients" in text or "add up" in text for text in warnings):
        facts.append({"code": "many_payments"})
    if any("burst of incoming" in text for text in warnings):
        facts.append({"code": "busy_recipient"})
    if first and account.get("age_days", 999) < 30 and any(fact["code"] != "new_device" for fact in facts):
        facts.append({"code": "new_account", "days": account["age_days"]})  # Useful to know, but never a reason to ask.
    return facts


def bank_note(case):
    """The recorded facts in plain words, danger first. No AI, so it cannot invent anything."""
    context, history = case.get("context") or {}, case["sender_history"]
    account, device = context.get("recipient_account", {}), context.get("device", {})
    reports, age = account.get("scam_reports_90d", 0), account.get("age_days")
    usual, earlier = history.get("recipient_median_paise") or history.get("median_paise"), history.get("recipient_prior_payments") or 0
    young = age is not None and age < 30
    asleep = account.get("asleep_days", 0)
    danger, normal, neutral = [], [], []
    if account.get("shops_confirming_swapped_qr", 0) >= 2:
        danger.append(f"{account['shops_confirming_swapped_qr']} shops found this account's QR code pasted over their own")
    if reports:
        danger.append(f"{reports} {'person' if reports == 1 else 'people'} reported the recipient as a scam in the last 90 days")
    if asleep >= ASLEEP_DAYS:
        danger.append(f"the recipient account was unused for {asleep} days and has just become active")
    if age is not None:
        (neutral if young else normal).append(f"the recipient account is {age} {'day' if age == 1 else 'days'} old" if age < 730 else f"the recipient account is {age // 365} years old")
    if device:
        (normal if device.get("recognised") else danger).append("the sender's phone is known" if device.get("recognised") else "the sender's phone was never used before")
    if usual:
        times = case["amount"] / usual
        (danger if times >= 3 else normal).append(f"the amount is {times:.1f} times the usual ₹{usual / 100:,.0f}")
    normal.append(f"the sender paid this person {earlier} {'time' if earlier == 1 else 'times'} before") if earlier else danger.append("the sender has never paid this person before")
    return " ".join(f"{label}: {'; '.join(items)}." for label, items in (("Danger signs", danger), ("Looks normal", normal), ("Not a sign by itself", neutral)) if items)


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

