"""Local, read-only risk estimates for simulated Laya screenings."""
from functools import lru_cache
import json
from math import exp, isfinite, log1p
from pathlib import Path


ARTIFACT = Path(__file__).with_name("models") / "screen-risk.json"
FEATURES = ("amount_ratio", "incoming_concentration",
            "mean_recent_amount", "mean_including_payment")
NEIGHBORS = 5


def features(case):
    """Use only information available at the screening instant."""
    history, incoming = case["sender_history"], case["recipient_activity"]
    typical = history["median_paise"]
    pair = history["recipient_median_paise"] or typical
    if not typical or not pair or type(history["prior_payments"]) is not int or history["prior_payments"] < 3:
        return None
    total = incoming["distinct_senders"]
    recent = incoming["distinct_senders_30m"]
    amount = case["amount"]
    spend = history["recent_amount_paise_10m"]
    count = history["recent_payments_10m"]
    if (any(type(v) is not int or v < 0 for v in (total, recent, count, spend, amount, typical, pair))
            or type(history["first_payment_to_recipient"]) is not bool
            or recent > total or not amount or bool(count) != bool(spend) or count > spend):
        return None
    # Shrink noisy ratios when only a few payers have been observed.
    # Compare the recent average before and after this payment in units of ₹500.
    # With no recent session the amount ratio already describes this payment.
    return (log1p(amount / pair),
            recent / (total + 4) if history["first_payment_to_recipient"] else 0.,
            log1p(spend / count / 50000) if count else 0.,
            log1p((spend + amount) / (count + 1) / 50000) if count else 0.)


def support_point(values, count):
    # Measure familiarity from activity alone, independently of Laya's confidence.
    return (*values[:3], log1p(count))


def supported(support, values, count):
    """Require several similar training examples before displaying a probability."""
    point = support_point(values, count)
    limit = support["radius"] ** 2
    neighbors = 0
    for sample in support["points"]:
        distance = sum(((x - y) / scale) ** 2
                       for x, y, scale in zip(point, sample, support["scale"], strict=True))
        if distance <= limit:
            neighbors += 1
            if neighbors >= NEIGHBORS:
                return True
    return False


def predict(model, values):
    z = model["intercept"] + sum(w * x for w, x in zip(model["weights"], values, strict=True))
    if not isfinite(z):
        raise ValueError("Non-finite risk estimate")
    return 1 / (1 + exp(-max(-40, min(40, z))))


@lru_cache(maxsize=1)
def load_model():
    try:
        model = json.loads(ARTIFACT.read_text(encoding="utf-8"))
        support = model["support"]
        if (model["schema"] != 2 or model["features"] != list(FEATURES)
                or support["neighbors"] != NEIGHBORS or len(support["points"]) < NEIGHBORS
                or len(support["scale"]) != 4
                or not all(isfinite(s) and s > 0 for s in [support["radius"], *support["scale"]])
                or not all(len(point) == 4 and all(isfinite(v) for v in point) for point in support["points"])
                or not isinstance(model["version"], str) or len(model["weights"]) != len(FEATURES)
                or not all(isfinite(w) and w >= 0 for w in model["weights"])
                or not isfinite(model["intercept"])):
            return None
        return model
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return None


def estimate(case, revision, policy):
    """Missing or unsupported estimates must never interfere with the ledger."""
    model = load_model()
    if not model or model.get("revision") != revision or model.get("policy") != policy:
        return {"unavailable": "model"}
    try:
        if case.get("safety_review"):
            return {"unavailable": "safety"}
        values = features(case)
        if values is None:
            return {"unavailable": "history"}
        if not model["amount_min"] <= case["amount"] <= model["amount_max"]:
            return {"unavailable": "amount"}
        if not supported(model["support"], values, case["sender_history"]["recent_payments_10m"]):
            return {"unavailable": "unfamiliar", "version": model["version"]}
        return {"version": model["version"], "probability": round(predict(model, values), 6),
                "target": "synthetic_risk", "advisory": True}
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return {"unavailable": "evidence"}
