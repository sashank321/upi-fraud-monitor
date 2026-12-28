"""Ablation: what do Laya, the reviewers and the risk score add to the rules? See docs/PIPELINE-COMPARISON.md."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from math import comb, sqrt
from pathlib import Path
from random import Random
from threading import Lock
import time

from replay_decisions import Fixture, MODEL_SCREEN_MIN_PAISE, ReplayStore, ROOT, fixtures, seed
from laya_decisions import LayaDecisionEngine, REVISION
from orchestration import PaymentOrchestrator, REVIEW_GROUPS, REVIEW_ORDER
from rules import SCREENING_POLICY, screening_context
from risk_scoring import estimate

SIMULATOR_SEED = 260412
UNSEEN_SEED = 771203
UNSEEN = (  # Written before any result was seen. Pairs marked * share the same amounts on purpose.
    ("first_payment_scam", True), ("takeover_mid_jump*", True), ("small_payment_drip", True),
    ("slow_mule_account", True), ("three_step_cashout", True),
    ("large_first_fee", False), ("lunch_rush", False), ("festival_shopping", False),
    ("mid_first_purchase", False), ("group_dinner*", False),
)


def unseen(per_family=20, seed_value=UNSEEN_SEED):
    rng = Random(seed_value)
    for name, risk in UNSEEN:
        for index in range(per_family):
            typical = rng.randint(17000, 41000)
            history = tuple(("canteen", round(typical * rng.uniform(.7, 1.3))) for _ in range(rng.randint(5, 15)))
            payee, recent, incoming = "new-recipient", (), ()
            if name == "first_payment_scam":
                amount = rng.randint(80000, 480000)
            elif name in {"takeover_mid_jump*", "group_dinner*"}:
                payee, amount = "canteen", round(typical * rng.uniform(2.3, 4.8))
            elif name == "small_payment_drip":
                amount = rng.randint(12000, 24000)
                recent = tuple((payee, rng.randint(12000, 24000)) for _ in range(rng.randint(5, 8)))
            elif name == "slow_mule_account":
                amount = rng.randint(30000, 200000)
                incoming = tuple(rng.sample(range(4, 28), 3) + rng.sample(range(40, 360), rng.randint(5, 9)))
            elif name == "three_step_cashout":
                amount = rng.randint(60000, 150000)
                recent = tuple((p, rng.randint(60000, 150000)) for p in ("canteen", "rent", "canteen")[:rng.randint(2, 3)])
            elif name == "large_first_fee":
                amount = rng.randint(500000, 2000000)
            elif name == "lunch_rush":
                amount = rng.randint(6000, 24900)
                incoming = tuple(rng.sample(range(2, 29), rng.randint(5, 12)) + rng.sample(range(40, 1300), rng.randint(5, 15)))
            elif name == "festival_shopping":
                payee, amount = "rent", rng.randint(40000, 90000)
                recent = tuple((("canteen", "rent", "new-recipient")[n % 3], rng.randint(40000, 90000))
                               for n in range(rng.randint(4, 6)))
            else:
                amount = rng.randint(60000, 300000)
                incoming = tuple(rng.sample(range(38, 1370), rng.randint(9, 22)))
            yield Fixture(f"{name}-{index + 1:02}", name, "unseen", risk, payee, amount, history, recent, incoming)


def snapshot(f):
    store = ReplayStore()
    try:
        seed(store, f)
        store.model_screen_min_paise = MODEL_SCREEN_MIN_PAISE
        ref, _ = store.transfer(f.payee, f.amount, f.id)
        return store.dialogue(ref)
    finally:
        store.db.close()


def screen_all(output):
    engine = LayaDecisionEngine.from_environment()
    rows = []
    inputs = [("simulator", f) for f in fixtures(SIMULATOR_SEED) if not f.safety] + [("unseen", f) for f in unseen()]
    for number, (group, f) in enumerate(inputs, 1):
        case = snapshot(f)
        row = {"id": f.id, "group": group, "cohort": f.cohort, "risk": f.risk, "amount": f.amount,
               "warnings": screening_context(case)[2], "direct": case["status"] == "settled",
               "score": estimate(case, REVISION, SCREENING_POLICY).get("probability"), "case": case}
        if not row["direct"]:
            started = time.perf_counter()
            row["screen"] = engine.decide(case, 30)
            row["laya_seconds"] = round(time.perf_counter() - started, 3)
        rows.append(row)
        if number % 60 == 0:
            print(number, "of", len(inputs), flush=True)
            output.write_text(json.dumps(rows), encoding="utf-8")
    output.write_text(json.dumps(rows), encoding="utf-8")


def panel(orchestrator, row):
    """All six reviewers, in the deployed order, without the early stop."""
    started = time.perf_counter()
    turns = [row["screen"]]
    for group in REVIEW_GROUPS:
        evidence = turns[:1] if group == REVIEW_GROUPS[1] else list(turns)
        with ThreadPoolExecutor(len(group)) as pool:
            turns += pool.map(lambda agent: orchestrator.review(row["case"], evidence, time.monotonic() + 45, agent), group)
    return {"votes": {t["agent"]: t["decision"] for t in turns[1:]},
            "models": {t["agent"]: t["model"] for t in turns[1:]},
            "seconds": round(time.perf_counter() - started, 2)}


def panel_ids(rows):
    """Every unwarned hold decides the full pipeline. Add samples to test the reviewers on their own."""
    chosen = {r["id"]: "decides" for r in rows if not r["direct"] and not r["warnings"] and r["screen"]["decision"] == "hold"}
    rng = Random(5)
    for warned in (False, True):
        for risk in (False, True):
            pool = [r["id"] for r in rows if not r["direct"] and bool(r["warnings"]) == warned and r["risk"] == risk
                    and r["id"] not in chosen]
            for name in rng.sample(pool, min(12, len(pool))):
                chosen[name] = "warned sample" if warned else "cleared sample"
    return chosen


def review_all(source, output, config, budget, workers):
    from app import load_config
    from hosted_agent import HostedModel
    from specialists import SpecialistTeam
    load_config(config)
    rows = {r["id"]: r for r in json.loads(source.read_text(encoding="utf-8"))}
    done = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
    orchestrator = PaymentOrchestrator(None, HostedModel.from_environment(), SpecialistTeam())
    todo = [(k, why) for k, why in panel_ids(rows.values()).items() 
            if k not in done or "unavailable" in done[k]["votes"].values()]
    end = time.monotonic() + budget
    saving = Lock()

    def work(item):
        if time.monotonic() < end:
            for attempt in range(3):
                result = {"why": item[1], **panel(orchestrator, rows[item[0]])}
                if "unavailable" not in result["votes"].values():
                    break
                time.sleep(61)  # Provider limits come from this batch. Let the failover cooldown end.
            with saving:
                done[item[0]] = result
                output.write_text(json.dumps(done, indent=1), encoding="utf-8")

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(work, todo))
    print("panels", len(done), "incomplete", sum("unavailable" in p["votes"].values() for p in done.values()))


def interval(k, n):
    if not n:
        return "n/a"
    p, z = k / n, 1.96
    mid, half = (p + z*z/2/n) / (1 + z*z/n), z * sqrt(p*(1-p)/n + z*z/4/n/n) / (1 + z*z/n)
    return f"{100*max(0, mid-half):.0f}-{100*min(1, mid+half):.0f}%"


def approved(entry):
    votes = list(entry["votes"].values())
    return "unavailable" not in votes and votes.count("settle") >= 4


def outcomes(row, panels):
    """Whether each version finally credits the payment."""
    rules = not row["warnings"]
    laya = row["direct"] or row["screen"]["decision"] == "clear"
    risky_score = row["score"] is not None and row["score"] >= .5
    entry = panels.get(row["id"])
    return {"rules only": rules, "rules + risk score": rules and not risky_score, "rules + Laya": laya,
            "full (rules + Laya + reviewers)": laya or (rules and bool(entry) and approved(entry))}


def exact_p(b, c):
    n = b + c
    return min(1, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2**n) if n else 1


def report(source, panel_file):
    rows = json.loads(source.read_text(encoding="utf-8"))
    panels = json.loads(panel_file.read_text(encoding="utf-8"))
    missing = [k for k, why in panel_ids(rows).items() if why == "decides" and k not in panels]
    print("Unreviewed deciding cases:", len(missing))
    for group in ("simulator", "unseen"):
        subset = [r for r in rows if r["group"] == group]
        results = [(r, outcomes(r, panels)) for r in subset]
        risky, safe = sum(r["risk"] for r in subset), sum(not r["risk"] for r in subset)
        print(f"\n## {group}: {risky} risky, {safe} ordinary")
        for name in results[0][1]:
            stopped = sum(r["risk"] and not o[name] for r, o in results)
            returned = sum(not r["risk"] and not o[name] for r, o in results)
            fixed = sum(o[name] != r["risk"] and o["rules only"] == r["risk"] for r, o in results)
            broken = sum(o[name] == r["risk"] and o["rules only"] != r["risk"] for r, o in results)
            print(f"{name:34} risky stopped {stopped}/{risky} ({interval(stopped, risky)})  ordinary returned "
                  f"{returned}/{safe} ({interval(returned, safe)})  vs rules: {fixed} fixed, {broken} broken, p={exact_p(fixed, broken):.3f}")
        by = defaultdict(list)
        for r, o in results:
            by[r["risk"], r["cohort"]].append(o)
        for (risk, cohort), items in sorted(by.items()):
            print(f"  {'risky   ' if risk else 'ordinary'} {cohort:28} credited of {len(items)}:",
                  [sum(o[n] for o in items) for n in items[0]])
    print("\n## Reviewers on their own")
    index = {r["id"]: r for r in rows}
    for why in ("decides", "cleared sample", "warned sample"):
        for risk in (False, True):
            e = [p for k, p in panels.items() if p["why"] == why and index[k]["risk"] == risk]
            print(f"{why:15} {'risky' if risk else 'ordinary':8} approved {sum(map(approved, e))}/{len(e)}, "
                  f"panels with an unavailable vote {sum('unavailable' in p['votes'].values() for p in e)}")
    for agent in REVIEW_ORDER:
        c = Counter((index[k]["risk"], p["votes"][agent]) for k, p in panels.items())
        print(f"{agent:20}", {("risky" if r else "ordinary") + " " + d: n for (r, d), n in sorted(c.items())})
    seconds = sorted(p["seconds"] for p in panels.values())
    laya = sorted(r["laya_seconds"] for r in rows if "laya_seconds" in r)
    print("panel seconds median", seconds[len(seconds)//2], "p95", seconds[int(.95*len(seconds))],
          "| Laya median", laya[len(laya)//2])
    screens = [r for r in rows if "screen" in r]
    for group in ("simulator", "unseen"):
        s = [r for r in screens if r["group"] == group and not r["warnings"]]
        print(f"Laya alone on unwarned {group}: held risky {sum(r['risk'] and r['screen']['decision']=='hold' for r in s)}/{sum(r['risk'] for r in s)}, "
              f"held ordinary {sum(not r['risk'] and r['screen']['decision']=='hold' for r in s)}/{sum(not r['risk'] for r in s)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("screen", "review", "report"))
    parser.add_argument("--screens", type=Path, default=ROOT / "data/pipeline-screens.json")
    parser.add_argument("--panels", type=Path, default=ROOT / "data/pipeline-panels.json")
    parser.add_argument("--config", type=Path, default=ROOT / "data/openbot.env")
    parser.add_argument("--budget", type=int, default=150, help="Seconds before the review stage stops. Run again to resume.")
    parser.add_argument("--workers", type=int, default=1, help="More than one can trigger provider rate limits.")
    args = parser.parse_args()
    if args.stage == "screen":
        screen_all(args.screens)
    elif args.stage == "review":
        review_all(args.screens, args.panels, args.config, args.budget, args.workers)
    else:
        report(args.screens, args.panels)
