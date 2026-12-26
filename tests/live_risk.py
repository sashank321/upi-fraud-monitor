"""Exercise the local Laya service and packaged scorer on disposable SQLite ledgers."""
import argparse
from collections import Counter
from math import log
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from replay_decisions import Fixture, fixtures, seed, LayaDecisionEngine, REVISION
from autonomous_store import AutonomousStore, MODEL_SCREEN_MIN_PAISE
from operations import ledger_status
from orchestration import PaymentOrchestrator
from risk_scoring import load_model


def edges():
    typical = (("canteen", 48500),) * 6
    concentrated = (4, 8, 12, 16, 60, 90, 120, 150, 180, 210)

    def case(name, amount, payee="canteen", history=typical, recent=(), incoming=(), safety=""):
        return Fixture(name, "edge", "edge", False, payee, amount, history, recent, incoming, safety)

    yield case("small-direct", 24999), "direct"
    yield case("screen-threshold", 25000), "score"
    yield case("no-history", 45000, history=()), "history"
    yield case("two-priors", 45000, history=typical[:2]), "history"
    yield case("three-priors", 45000, history=typical[:3]), "score"
    yield case("reported", 25000, safety="remote_access"), "stop"
    yield case("large-first", 500000, "rent"), "amount"
    yield case("high-velocity", 45000, recent=(("canteen", 5000),) * 12), "unfamiliar"
    yield case("below-concentration", 24999, "rent", incoming=concentrated + (240,)), "direct"
    yield case("exact-concentration", 24999, "rent", incoming=concentrated), "score"
    model = load_model()
    for delta in (-1, 0, 1):
        low, high = model["amount_min"] + delta, model["amount_max"] + delta
        yield case(f"minimum{delta:+}", low, "rent", (("canteen", 17000),) * 5,
                   incoming=concentrated), "amount" if delta < 0 else "score"
        yield case(f"maximum{delta:+}", high, history=(("canteen", 225000),) * 5), (
            "amount" if delta > 0 else "score")


def run(engine, f):
    with TemporaryDirectory() as folder:
        store = AutonomousStore(Path(folder) / "ledger.sqlite3", model_screen_min_paise=0)
        seed(store, f)
        # Seed historical payments first, then restore the normal admission policy.
        store.model_screen_min_paise = MODEL_SCREEN_MIN_PAISE
        signals = [f.safety] if f.safety else []
        ref, created = store.transfer(f.payee, f.amount, f.id, safety_signals=signals)
        assert store.dialogue(ref)["sender_history"]["recent_payments_10m"] == len(f.recent), f.id
        assert created and store.transfer(f.payee, f.amount, f.id, safety_signals=signals) == (ref, False)
        worker = PaymentOrchestrator(store, None, SimpleNamespace(models={}), engine)
        screened = worker.run_next("screening")
        case = store.dialogue(ref)
        turn = case["turns"][0]
        assessment = turn["assessment"]
        state = case["status"]
        probability = None
        if screened:
            assert assessment.get("checkpoint_revision") == REVISION, (f.id, turn["summary"])
            risk = assessment["risk"]
            probability = risk.get("probability")
            reason = risk.get("unavailable", "score")
            if reason == "score":
                assert 0 < probability < 1 and risk["version"] == load_model()["version"]
            else:
                assert probability is None
            if assessment["risk_reasons"]:
                assert state == "held", f.id
            assert state == ("settled" if turn["decision"] == "clear" else "held")
        else:
            assert assessment["model_skipped"] and "risk" not in assessment
            reason = "stop" if f.safety else "direct"
            assert state == ("cancelled" if f.safety else "settled")
        if state == "held":
            assert store.receiver_receipt(ref, f.payee)["credit_status"] == "pending"
            store.cancel_pending(ref, "test-cleanup")
        credit = store.receiver_receipt(ref, f.payee)["credit_status"]
        assert credit == ("credited" if state == "settled" else "not_credited")
        final = store.dialogue(ref)
        assert final["net_postings_paise"] == 0 and len(final["journal"]) == 4
        status = ledger_status(store.path)
        assert status["balanced"] and status["reserved_paise"] == 0
        return state, reason, probability


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-cohort", type=int, default=5, choices=range(61), metavar="0..60",
                        help="Fresh samples per scenario family. Zero runs just the edge cases.")
    parser.add_argument("--recheck", action="store_true",
                        help="Also repeat the four risky credits from the earlier archived replay")
    args = parser.parse_args()
    engine = LayaDecisionEngine.from_environment()
    if not engine.ready() or not load_model():
        raise RuntimeError("Running local Laya checkpoint and packaged risk model required")
    print(REVISION, load_model()["version"])
    for f, expected in edges():
        state, reason, p = run(engine, f)
        print(f.id, state, reason, p, flush=True)
        assert reason == expected, f.id
        if f.id in {"high-velocity", "exact-concentration", "large-first"} or f.id.startswith("minimum"):
            assert state == "held", f.id
    counts, outcomes, coverage = Counter(), Counter(), Counter()
    errors, losses = [], []
    for f in fixtures(seed=781923):
        if counts[f.cohort] >= args.per_cohort:
            continue
        counts[f.cohort] += 1
        state, reason, p = run(engine, f)
        label = "risky" if f.risk else "ordinary"
        outcomes[label, state] += 1
        coverage[label, reason] += 1
        if p is not None:
            errors.append((p - f.risk) ** 2)
            losses.append(-log(p if f.risk else 1 - p))
        if (state == "settled") == f.risk:
            print("Review", f.id, state, reason, p, flush=True)
        if sum(counts.values()) % 90 == 0:
            print("Processed", sum(counts.values()), flush=True)
    print("Generated", sum(counts.values()), outcomes, coverage)
    if errors:
        print("Displayed", len(errors), "Brier", round(sum(errors) / len(errors), 5),
              "log loss", round(sum(losses) / len(losses), 5))
    if args.recheck:
        # Keep previously observed failures separate from fresh-batch metrics.
        missed = {"risky_split_payments-38", "risky_split_payments-51",
                  "risky_split_payments-26", "concentrated_new_recipient-41"}
        for f in fixtures():
            if f.id in missed:
                print("Earlier miss", f.id, *run(engine, f), flush=True)
                missed.remove(f.id)
        assert not missed, missed


if __name__ == "__main__":
    main()
