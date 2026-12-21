"""Paired policy evaluation without network access. See docs/DECISION-POLICY.md."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from autonomous_store import AutonomousStore, MODEL_SCREEN_MIN_PAISE
from benchmark_holdout import Fixture, fixtures, seed
from laya_decisions import LayaDecisionEngine, MODEL, REVISION


class ReplayStore(AutonomousStore):
    # One isolated connection per fixture. Reuse admission, SQL evidence and ledger transitions.
    @contextmanager
    def connection(self):
        try:
            yield self.db
        finally:
            self.db.rollback()  # End read snapshots just as closing a file connection would.

    def __init__(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        super().__init__(Path(":memory:"), model_screen_min_paise=0)


def screen(fixture, probability):
    store = ReplayStore()
    try:
        seed(store, fixture)
        store.model_screen_min_paise = MODEL_SCREEN_MIN_PAISE
        ref, _ = store.transfer(fixture.payee, fixture.amount, fixture.id,
                                safety_signals=[fixture.safety] if fixture.safety else [])
        case = store.dialogue(ref)
        if case["status"] == "screening":
            claimed, lease = store.claim_run("screening")
            assert claimed == ref
            answer = {"choice": "clear" if probability > .5 else "hold",
                      "probabilities": {"clear": probability, "hold": 1 - probability}}
            turn = LayaDecisionEngine.validate({"model": MODEL, "revision": REVISION, "answer": answer},
                                                "screen", case)
            turn["audience"] = "Replay"
            assert store.publish_turn(ref, lease, turn)
            case = store.dialogue(ref)
        assert case["net_postings_paise"] == 0
        credit = store.receiver_receipt(ref, fixture.payee)["credit_status"]
        assert credit == {"held": "pending", "settled": "credited", "cancelled": "not_credited"}[case["status"]]
        return case["status"]
    finally:
        store.db.close()


def evaluate(inputs):
    results = []
    for f, p in inputs:
        status = screen(f, p)
        results.append({"id": f.id, "risk": f.risk, "outcome": status, "cohort": f.cohort})
    return results


def summary(rows):
    return dict(sorted(Counter(("risk" if r["risk"] else "ordinary") + "_" + r["outcome"]
                               for r in rows).items()))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Saved labelled Laya benchmark JSON")
    parser.add_argument("--paired", type=Path, help="Earlier outcomes on a subset of the archive")
    parser.add_argument("--seed", type=int, default=86421)
    parser.add_argument("--save", type=Path, help="Write per-case outcomes to a new file")
    args = parser.parse_args()
    if args.archive:
        data = json.loads(args.archive.read_text(encoding="utf-8-sig"))
        if (data["model"], data["revision"]) != (MODEL, REVISION):
            raise ValueError("Checkpoint mismatch")
        scores = {r["id"]: r["shadow"]["clear_probability"] for r in data["screenings"]}
        if len(scores) != len(data["fixtures"]) or len(scores) != len(data["screenings"]):
            raise ValueError("Incomplete archive")
        cases = [Fixture(**f) for f in data["fixtures"]]
        rows = evaluate((f, scores[f.id]) for f in cases)
        print("Fixed archived probabilities", summary(rows))
    else:
        # Isolate deterministic guards under an intentionally overconfident model.
        rows = evaluate((f, .99) for f in fixtures(args.seed))
        print("Synthetic stress test, constant 99% clear", summary(rows))
    if args.paired:
        before = json.loads(args.paired.read_text(encoding="utf-8-sig"))
        after = {r["id"]: r for r in rows}
        baseline = [{"outcome": r.get("after", r.get("outcome")), "risk": r["risk"]} for r in before]
        matched = [after[r["id"]] for r in before]
        assert len(set(r["id"] for r in matched)) == len(matched)
        assert all(a["risk"] == b["risk"] for a, b in zip(matched, baseline))
        print("Paired baseline", summary(baseline), "candidate", summary(matched))
        print("Changes", Counter((a["cohort"], b["outcome"], a["outcome"])
                                 for a, b in zip(matched, baseline) if a["outcome"] != b["outcome"]))
    if args.save:
        with args.save.open("x", encoding="utf-8") as output:
            json.dump(rows, output, indent=2)


if __name__ == "__main__":
    main()
