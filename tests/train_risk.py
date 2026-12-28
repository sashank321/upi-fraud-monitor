"""Fit and evaluate a logistic model using archived, synthetic Laya screenings."""
import argparse
from collections import defaultdict
import hashlib
import json
from math import log, log1p
from pathlib import Path
from random import Random

import numpy as np
from replay_decisions import Fixture, MODEL_SCREEN_MIN_PAISE, ROOT, ReplayStore, fixtures, seed
from laya_decisions import MODEL, REVISION
from rules import SCREENING_POLICY
from risk_scoring import ARTIFACT, FEATURES, NEIGHBORS, features, predict, support_point, supported


def hold_log_odds(p):
    if not 0 <= p <= 1:
        raise ValueError("Invalid archived score")
    p = min(.98, max(.02, p))
    return log(p / (1 - p))


def previous_features(case, x, p):
    """Reconstruct the first model for paired comparisons on the same partitions."""
    history = case["sender_history"]
    typical = history["median_paise"]
    pair = history["recipient_median_paise"] or typical
    spend = history["recent_amount_paise_10m"]
    return (hold_log_odds(p), x[0], log1p(spend / 100000), log1p(spend / typical),
            log1p(history["recent_amount_to_recipient_paise_10m"] / pair), x[1])


def snapshot(f):
    # Apply the current admission rules before extracting point-in-time evidence.
    store = ReplayStore()
    try:
        seed(store, f)
        store.model_screen_min_paise = MODEL_SCREEN_MIN_PAISE
        ref, _ = store.transfer(f.payee, f.amount, f.id, safety_signals=[f.safety] if f.safety else [])
        case = store.dialogue(ref)
        if case["status"] != "screening":
            return None
        if case["sender_history"]["recent_payments_10m"] != len(f.recent):
            raise ValueError("Fixture activity differs from the stored snapshot")
        return case
    finally:
        store.db.close()


def samples(data, previous):
    if (data["model"], data["revision"]) != (MODEL, REVISION):
        raise ValueError("Wrong checkpoint")
    rows = {r["id"]: r for r in data["screenings"]}
    if len(rows) != len(data["screenings"]):
        raise ValueError("Duplicate archive entry")
    for item in data["fixtures"]:
        f = Fixture(**item)
        row = rows.pop(f.id)
        if (row["amount_paise"], row["risk"], row["cohort"]) != (f.amount, f.risk, f.cohort):
            raise ValueError("Fixture and archived score do not match")
        case = snapshot(f)
        if case is None:
            continue
        p = 1 - row["shadow"]["clear_probability"]
        x = features(case)
        if x is None:
            raise ValueError("Invalid archived score or missing history")
        previous[f.id] = previous_features(case, x, p)
        yield f, p, x
    if rows:
        raise ValueError("Unmatched screenings")


def partition(records):
    # Cohorts are used only to balance the partitions. Keep identical vectors together.
    groups = defaultdict(list)
    for record in records:
        groups[record[0].cohort].append(record)
    splits = [[], [], []]
    membership = {}
    rng = Random(7321)
    for key in sorted(groups):
        group = sorted(groups[key], key=lambda r: r[0].id)
        rng.shuffle(group)
        n = max(1, round(len(group) / 5))
        for i, record in enumerate(group):
            index = membership.setdefault(record[2], 2 if i < n else 1 if i < 2*n else 0)
            splits[index].append(record)
    return splits


def fit(x, y, penalty):
    # Projected gradient descent. Increasing a single risk signal cannot lower the score.
    center, scale = x.mean(axis=0), np.maximum(x.std(axis=0), 1e-6)
    z = (x - center) / scale
    w = np.zeros(x.shape[1])
    b = 0.
    for _ in range(2500):
        error = 1 / (1 + np.exp(-np.clip(z @ w + b, -40, 40))) - y
        w = np.maximum(0, w - .3 * (z.T @ error / len(y) + penalty * w))
        b -= .3 * error.mean()
    return w / scale, b - center @ (w / scale)


def calibrated(train, calibration, columns):
    x = np.array([v for _, _, v in train])[:, columns]
    y = np.array([f.risk for f, _, _ in train], dtype=float)
    w, b = fit(x, y, .025)
    z = np.array([v for _, _, v in calibration])[:, columns] @ w + b
    labels = np.array([f.risk for f, _, _ in calibration], dtype=float)
    slope, offset = fit(z[:, None], labels, .025)
    weights = np.zeros(len(train[0][2]))
    weights[columns] = w * slope[0]
    return {"intercept": round(float(offset + slope[0]*b), 10), "weights": weights.round(10).tolist()}


def fit_support(train):
    # Use only the fitting subset. Exclude the sample itself from its neighbor count.
    points = np.round([support_point(x, len(f.recent)) for f, _, x in train], 6)
    scales = np.maximum(points.std(axis=0), .05).round(8)
    distances = np.linalg.norm((points[:, None, :] - points) / scales, axis=2)
    kth = np.partition(distances, NEIGHBORS, axis=1)[:, NEIGHBORS]
    return {"points": points.tolist(), "scale": scales.tolist(), "neighbors": NEIGHBORS,
            "radius": round(float(np.quantile(kth, .975)), 8)}


def in_scope(model, row):
    f, _, x = row
    return (model["amount_min"] <= f.amount <= model["amount_max"]
            and supported(model["support"], x, len(f.recent)))


def fit_model(train_set, cal):
    amounts = [f.amount for f, _, _ in train_set]
    model = {"schema": 2, "revision": REVISION, "policy": SCREENING_POLICY, "features": list(FEATURES),
             "amount_min": min(amounts), "amount_max": max(amounts), "support": fit_support(train_set),
             **calibrated(train_set, cal, list(range(len(FEATURES))))}
    digest = hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest()[:12]
    model["version"] = "synthetic-risk-v2-" + digest
    return model


def metrics(labels, scores):
    if not labels:
        return {"n": 0}
    y = np.asarray(labels, dtype=float)
    p = np.clip(scores, 1e-10, 1 - 1e-10)
    return {"n": len(y), "risk_labels": int(y.sum()), "mean_probability": round(float(p.mean()), 5),
            "brier": round(float(np.mean((p - y)**2)), 5),
            "log_loss": round(float(-np.mean(y*np.log(p) + (1-y)*np.log1p(-p))), 5)}


def stress_test(records):
    """Refit without a whole scenario family. Measure extrapolation, even beyond amount support."""
    results = {}
    for group in sorted({f.cohort for f, _, _ in records}):
        remaining = [r for r in records if r[0].cohort != group]
        tr, cal, _ = partition(remaining)
        model = fit_model(tr, cal)
        excluded = [r for r in records if r[0].cohort == group]
        shown = [row for row in excluded if in_scope(model, row)]
        results[group] = {"all": evaluate(model, excluded), "displayed": evaluate(model, shown)}
    return results


def evaluate(model, rows):
    return metrics([f.risk for f, _, _ in rows], [predict(model, x) for _, _, x in rows])


def with_confidence(rows):
    return [(f, p, (hold_log_odds(p), *x)) for f, p, x in rows]


def cross_validate(records):
    """Reserve one development fold for calibration and another for evaluation."""
    Random(2026).shuffle(records)
    folds = [records[i::5] for i in range(5)]
    scores = {"activity": [], "combined": []}
    labels = []
    for i, test in enumerate(folds):
        cal = folds[i - 1]
        train_set = [r for j, fold in enumerate(folds) if j not in (i, (i - 1) % 5) for r in fold]
        labels.extend(f.risk for f, _, _ in test)
        for name in scores:
            tr, ca, te = train_set, cal, test
            if name == "combined":
                tr, ca, te = map(with_confidence, (tr, ca, te))
            candidate = calibrated(tr, ca, list(range(len(tr[0][2]))))
            scores[name].extend(predict(candidate, x) for _, _, x in te)
    return {name: metrics(labels, values) for name, values in scores.items()}


def fresh_stress(model, baseline, excluded_amounts):
    """Isolate activity features on new fixtures without invoking a live Laya server."""
    hold = .5
    batch = fixtures(seed=98231, excluded_amounts=excluded_amounts)
    current, previous = [], []
    for f in batch:
        case = snapshot(f)
        if case is None:
            continue
        x = features(case)
        current.append((f, hold, x))
        previous.append((f, hold, previous_features(case, x, hold)))
    shown = [row for row in current if in_scope(model, row)]
    return {"generated": len(batch), "fixed_hold": hold, "previous": evaluate(baseline, previous),
            "activity": evaluate(model, current), "displayed": evaluate(model, shown)}


def train(data, stress=False):
    previous = {}
    records = list(samples(data, previous))
    train_set, cal, test = partition(records)
    model = fit_model(train_set, cal)
    def old(rows):
        return [(f, p, previous[f.id]) for f, p, _ in rows]
    baseline = calibrated(old(train_set), old(cal), list(range(6)))
    # Compare all models before withholding estimates, and report coverage separately.
    shown = [row for row in test if in_scope(model, row)]
    labels = [f.risk for f, _, _ in test]
    result = {"training": len(train_set), "calibration": len(cal), "test": len(test),
              "previous": evaluate(baseline, old(test)), "displayed": evaluate(model, shown),
              "raw_hold": metrics(labels, [p for _, p, _ in test])}
    result["activity"] = evaluate(model, test)
    result["hold_only"] = evaluate(calibrated(old(train_set), old(cal), [0]), old(test))
    combined = calibrated(with_confidence(train_set), with_confidence(cal), list(range(len(FEATURES) + 1)))
    result["combined"] = evaluate(combined, with_confidence(test))
    if stress:
        result["development"] = cross_validate(train_set + cal)
        result["unseen_family"] = stress_test(records)
        result["fresh_activity"] = fresh_stress(model, baseline, {f["amount"] for f in data["fixtures"]})
    return model, result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ROOT / "data/holdout-540-results.json")
    parser.add_argument("--stress", action="store_true", help="Test omitted families and fresh activity")
    parser.add_argument("--export", action="store_true", help="Replace the packaged risk model")
    args = parser.parse_args()
    model, report = train(json.loads(args.archive.read_text(encoding="utf-8-sig")), args.stress)
    print(json.dumps({"version": model["version"], "evaluation": report}, indent=2))
    if args.export:
        ARTIFACT.parent.mkdir(exist_ok=True)
        staged = ARTIFACT.with_suffix(".tmp")
        staged.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
        staged.replace(ARTIFACT)
