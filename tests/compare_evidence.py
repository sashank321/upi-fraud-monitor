"""Does independent evidence help, and do the AI reviewers use it better than simple rules?

Labels, context probabilities and the points rule were fixed before the held-out run. See docs/PIPELINE-COMPARISON.md.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import json
from pathlib import Path
from random import Random
import time
from unittest.mock import patch

from compare_pipelines import exact_p, interval, unseen
from replay_decisions import LayaDecisionEngine, MODEL_SCREEN_MIN_PAISE, ReplayStore, ROOT, seed
from laya_decisions import context_concerns, screening_context
from laya_decisions import SMALL_NEW_ACCOUNT_PAISE
from orchestration import COORDINATOR, PaymentOrchestrator, REVIEW_GROUPS, REVIEW_ORDER, SPECIALIST_GROUP
from payments import CONTEXT_SCENARIOS

# How the reviewers' votes were counted while they still decided payments, until 28 December 2026.
SPECIALIST_OBJECTIONS, CLEARABLE_WARNING_PAISE = 2, 2_000_000
SEEDS = {"dev": 881001, "test": 990417, "rerun": 335577}
# Chance of a new device, an account under 30 days old, and a scam report. Invented, and the main driver of the result.
CONTEXT = {
    "first_payment_scam": (.05, .65, .45), "takeover_mid_jump*": (.80, 0, .02), "small_payment_drip": (.30, .60, .40),
    "slow_mule_account": (.05, .75, .50), "three_step_cashout": (.75, .50, .30),
    "large_first_fee": (.07, .12, .03), "lunch_rush": (.07, .12, .03), "festival_shopping": (.07, 0, .03),
    "mid_first_purchase": (.07, .12, .03), "group_dinner*": (.07, 0, .03),
}


def context(rng, cohort):
    device, young, reported = CONTEXT[cohort]
    recognised = rng.random() >= device
    return {"device": {"recognised": recognised, "first_seen_days_ago": rng.randint(60, 900) if recognised else 0},
            "recipient_account": {"age_days": rng.randint(1, 29) if rng.random() < young else rng.randint(90, 2200),
                                  "scam_reports_90d": rng.randint(1, 4) if rng.random() < reported else 0}}


def run(split, per_family, output, config):
    from app import load_config
    from hosted_agent import HostedModel
    from specialists import SpecialistTeam
    load_config(config)
    worker = PaymentOrchestrator(None, HostedModel.from_environment(), SpecialistTeam(), LayaDecisionEngine.from_environment())
    done = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
    rng = Random(SEEDS[split] + 1)
    cases = [(f, context(rng, f.cohort)) for f in unseen(per_family, SEEDS[split])]
    for number, (f, facts) in enumerate(cases, 1):
        if f.id in done:
            continue
        store = ReplayStore()
        try:
            seed(store, f)
            store.model_screen_min_paise = MODEL_SCREEN_MIN_PAISE
            with patch.dict(CONTEXT_SCENARIOS, {"generated": facts}):
                ref, _ = store.transfer(f.payee, f.amount, f.id, scenario="generated")
            case = store.dialogue(ref)
        finally:
            store.db.close()
        row = {"risk": f.risk, "cohort": f.cohort, "amount": f.amount, "context": facts, "direct": case["status"] == "settled",
               "warnings": screening_context(case)[2], "concerns": context_concerns(case)}
        if not row["direct"]:
            screen = worker.decision_engine.decide("screen", case, [], 30)
            row["laya"] = screen["decision"]
            if screen["decision"] == "hold":
                for _ in range(3):
                    started, turns = time.perf_counter(), [screen]
                    for group in REVIEW_GROUPS:
                        # Sequential groups, concurrent members, exactly as deployed but without the early stop.
                        with ThreadPoolExecutor(len(group)) as pool:
                            turns += pool.map(lambda agent: worker.review(case, list(turns), time.monotonic() + 45, agent), group)
                    row.update(votes={t["agent"]: t["decision"] for t in turns[1:]}, seconds=round(time.perf_counter() - started, 1),
                               summaries={t["agent"]: t["summary"] for t in turns[1:]})
                    if "unavailable" not in row["votes"].values():
                        break
                    time.sleep(61)
        done[f.id] = row
        output.write_text(json.dumps(done, indent=1), encoding="utf-8")
        if number % 10 == 0:
            print(number, "of", len(cases), flush=True)


def outcomes(row):
    """Whether each version credits the payment."""
    c = row["context"]
    young = "First payment to a recipient account opened within the last 30 days" in row["concerns"]
    points = (not c["device"]["recognised"]) + young + 2 * bool(c["recipient_account"]["scam_reports_90d"]) + bool(row["warnings"])
    votes = row.get("votes")
    panel = row["direct"] or row.get("laya") == "clear" or bool(
        votes and "unavailable" not in votes.values() and votes[COORDINATOR] == "settle"
        and [votes[a] for a in SPECIALIST_GROUP].count("reverse") < SPECIALIST_OBJECTIONS)
    return {"rules, no new evidence": not row["warnings"],
            "rules + evidence points": points < 2,
            "AI panel, warnings always return": panel and not row["warnings"],
            "AI panel, may clear warnings": panel,
            "earlier: panel on concerns": panel if row["concerns"] else True,
            "fixed rules: any concern": not row["concerns"],
            "current: fixed rules": not row["concerns"] or bool(len(row["concerns"]) == 1 and young and row["amount"] <= SMALL_NEW_ACCOUNT_PAISE),
            "AI panel, clears up to the limit": panel and not (row["warnings"] and row["amount"] > CLEARABLE_WARNING_PAISE)}


def report(output):
    rows = list(json.loads(output.read_text(encoding="utf-8")).values())
    results = [(r, outcomes(r)) for r in rows]
    names = list(results[0][1])
    risky, safe = sum(r["risk"] for r in rows), sum(not r["risk"] for r in rows)
    for name in names:
        stopped, returned = sum(r["risk"] and not o[name] for r, o in results), sum(not r["risk"] and not o[name] for r, o in results)
        base = "rules + evidence points"
        better = sum((o[name] != r["risk"]) > (o[base] != r["risk"]) for r, o in results)
        worse = sum((o[name] != r["risk"]) < (o[base] != r["risk"]) for r, o in results)
        print(f"{name:34} risky stopped {stopped}/{risky} ({interval(stopped, risky)})  ordinary returned {returned}/{safe} "
              f"({interval(returned, safe)})  correct {risky - (risky - stopped) + safe - returned}/{len(rows)}  "
              f"vs points: +{better} -{worse} p={exact_p(better, worse):.3f}")
    by = defaultdict(list)
    for r, o in results:
        by[r["risk"], r["cohort"]].append(o)
    for (risk, cohort), items in sorted(by.items()):
        print(f"  {'risky   ' if risk else 'ordinary'} {cohort:22} credited of {len(items)}:", [sum(o[n] for o in items) for n in names])
    panels = [r for r in rows if "votes" in r]
    print("panels", len(panels), "incomplete", sum("unavailable" in r["votes"].values() for r in panels),
          "identical six votes", sum(len({v == "settle" for v in r["votes"].values()}) == 1 for r in panels),
          "median seconds", sorted(r["seconds"] for r in panels)[len(panels)//2])
    same = [sum((r["votes"][a] == "settle") == (r["votes"][b] == "settle") for r in panels) / len(panels) for a, b in combinations(REVIEW_ORDER, 2)]
    skipped = [r for r in panels if not r["concerns"]]
    print(f"Without a concern, reviewers released {sum(outcomes(r)['AI panel, may clear warnings'] for r in skipped)} of {len(skipped)}. Fixed rules now decide.")
    print("pair agreement mean", round(sum(same) / len(same), 2), "min", round(min(same), 2))
    for agent in REVIEW_ORDER:
        c = Counter(("risky" if r["risk"] else "ordinary") + " " + r["votes"][agent] for r in panels)
        print(f"{agent:20}", dict(sorted(c.items())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("run", "report"))
    parser.add_argument("--split", choices=SEEDS, default="test")
    parser.add_argument("--per-family", type=int, default=8)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--config", type=Path, default=ROOT / "data/openbot.env")
    args = parser.parse_args()
    path = args.output or ROOT / f"data/evidence-{args.split}.json"
    run(args.split, args.per_family, path, args.config) if args.stage == "run" else report(path)
