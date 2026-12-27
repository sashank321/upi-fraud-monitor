"""Does one well-instructed reviewer do as well as six? Based on Wang et al., ACL 2024 (2024.acl-long.331).

Uses the unseen payments and saved panel votes from compare_evidence.py. Only payments with a phone or recipient concern
reach reviewers, so only those are compared. The instructions and examples were fixed before the first run.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from random import Random
import time
from unittest.mock import patch

from compare_evidence import SEEDS, context, outcomes
from compare_pipelines import exact_p, interval, unseen
from replay_decisions import MODEL_SCREEN_MIN_PAISE, ReplayStore, ROOT, seed
from hosted_agent import HostedModel
from orchestration import COORDINATOR, PaymentOrchestrator
from payments import CONTEXT_SCENARIOS
from specialists import SpecialistTeam

TASK = (
    "You alone decide this payment. Work through three areas in order: payment behaviour, recipient account, device. "
    "Danger signs are: scam reports about the recipient, a recipient account opened within about a month, shops confirming its QR code in place "
    "of theirs, a device never used before, and a jump of several times the usual amount or a run of large payments in ten minutes. "
    "Choose reverse if the recipient account or the device holds a danger sign, unless a recorded fact directly answers it. "
    "Choose settle if payment behaviour is the only unusual area. "
    "Example 1: 6 times the usual amount, recipient account 700 days old with no reports, device used for 300 days. Decision: settle, because only the amount is unusual. "
    "Example 2: usual amount, recipient account 12 days old with 2 scam reports, known device. Decision: reverse, because the recipient account is dangerous. "
    "Example 3: 4 times the usual amount to a familiar recipient, device never seen before. Decision: reverse, because someone else may hold the phone. "
    "Example 4: small amount to a recipient paid many times before, account 900 days old, device never seen before, no other unusual activity. Decision: settle, "
    "because a long record with this recipient answers the new device. ")


def cases(split):
    rng = Random(SEEDS[split] + 1)
    for f in unseen(8, SEEDS[split]):
        facts, store = context(rng, f.cohort), ReplayStore()
        try:
            seed(store, f)
            store.model_screen_min_paise = MODEL_SCREEN_MIN_PAISE
            with patch.dict(CONTEXT_SCENARIOS, {"generated": facts}):
                ref, _ = store.transfer(f.payee, f.amount, f.id, scenario="generated")
            yield f.id, store.dialogue(ref)
        finally:
            store.db.close()


def ask(worker, case):
    for wait in (0, 5, 20, 61):
        time.sleep(wait)
        for _, provider in worker.pool.attempts(COORDINATOR):
            started = time.perf_counter()
            try:
                turn = worker.request_assessment(provider, "case-brief", case, [], TASK, 30)
                return {"decision": turn["decision"], "summary": turn["summary"], "model": turn["model"], "seconds": round(time.perf_counter() - started, 1)}
            except Exception as error:  # Every failure is retried, then recorded as unavailable.
                problem = type(error).__name__
    return {"decision": "unavailable", "summary": problem, "model": None, "seconds": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("run", "report"))
    parser.add_argument("--config", type=Path, default=ROOT / "data/openbot.env")
    args = parser.parse_args()
    path = ROOT / "data/single-reviewer.json"
    saved = {split: json.loads((ROOT / f"data/evidence-{split}.json").read_text(encoding="utf-8")) for split in ("test", "rerun")}
    chosen = {(split, key): row for split, rows in saved.items() for key, row in rows.items() if row["concerns"] and "votes" in row}
    if args.stage == "run":
        from app import load_config
        load_config(args.config)
        worker = PaymentOrchestrator(None, HostedModel.from_environment(), SpecialistTeam(), None)
        work = [(split, key, case) for split in saved for key, case in cases(split) if (split, key) in chosen]
        with patch.object(PaymentOrchestrator, "agent_name", staticmethod(lambda agent: "Payment Reviewer")), ThreadPoolExecutor(4) as pool:
            answers = list(pool.map(lambda item: ask(worker, item[2]), work))
        path.write_text(json.dumps({f"{split}/{key}": answer for (split, key, _), answer in zip(work, answers)}, indent=1), encoding="utf-8")
    answers = json.loads(path.read_text(encoding="utf-8"))
    rows = [(row, {"six reviewers": outcomes(row)["AI panel, may clear warnings"], "one reviewer": answers[f"{split}/{key}"]["decision"] == "settle",
                   "always return": False}) for (split, key), row in chosen.items()]
    risky, safe = sum(r["risk"] for r, _ in rows), sum(not r["risk"] for r, _ in rows)
    right = lambda name: [released != r["risk"] for r, o in rows for released in [o[name]]]
    base = right("six reviewers")
    for name in rows[0][1]:
        now = right(name)
        stopped, released = sum(r["risk"] and not o[name] for r, o in rows), sum(not r["risk"] and o[name] for r, o in rows)
        better, worse = sum(a > b for a, b in zip(now, base)), sum(a < b for a, b in zip(now, base))
        print(f"{name:14} risky returned {stopped}/{risky} ({interval(stopped, risky)})  ordinary released {released}/{safe} ({interval(released, safe)})  "
              f"correct {sum(now)}/{len(rows)}  against six: +{better} -{worse} p={exact_p(better, worse):.2f}")
    times = sorted(a["seconds"] for a in answers.values() if a["seconds"])
    print("one reviewer: median seconds", times[len(times) // 2], "unavailable", sum(a["decision"] == "unavailable" for a in answers.values()),
          "models", sorted({a["model"] for a in answers.values() if a["model"]}))
    panels = sorted(r["seconds"] for r, _ in rows)
    print("six reviewers: median seconds", panels[len(panels) // 2])


if __name__ == "__main__":
    main()
