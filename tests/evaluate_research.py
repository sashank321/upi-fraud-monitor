"""Would two ideas from published studies help here? No network. See docs/UPI-FRAUD-RESEARCH.md.

1. A daily shop sign on the customer's paid screen: how soon does a shopkeeper notice a swapped code?
2. A green "trusted" mark on familiar recipients: how often would it sit on a risky payment?
"""
from collections import Counter
import json
from random import Random
from statistics import median
from unittest.mock import patch

from compare_evidence import SEEDS, context
from compare_pipelines import unseen
from evaluate_quiet_shop import DAY, START, SWAP_HOUR, trade
from payments import CONTEXT_SCENARIOS
from replay_decisions import ReplayStore, seed

SHOPS = 200


def shop_sign():
    print("Shops that notice a swapped code within 3 days, and the median delay, if the owner glances at some customers' screens")
    for per_day in (5, 10, 20, 40):
        for keep, name in ((0, "every code swapped"), (.5, "half the payments lost")):
            found = []
            for glance in (.05, .1, .25):
                rng, hours = Random(4000 + per_day), []
                for _ in range(SHOPS):
                    times = trade(rng, per_day, 34, weekly_off=None, wobble=.3)
                    swap = START + 30 * DAY + SWAP_HOUR * 3600
                    seen = next((t for t in times if swap <= t < swap + 3 * DAY and rng.random() >= keep and rng.random() < glance), None)
                    if seen:
                        hours.append((seen - swap) / 3600)
                found.append(f"1 in {round(1 / glance)}: {100 * len(hours) / SHOPS:.0f}% ({median(hours):.0f} h)")
            print(f"  {per_day:3} a day, {name:22}", "  ".join(found))


def recipient_marks():
    marks = Counter()
    for split in ("test", "rerun"):
        rng = Random(SEEDS[split] + 1)
        for case in unseen(8, SEEDS[split]):
            facts, store = context(rng, case.cohort), ReplayStore()
            try:
                seed(store, case)
                with patch.dict(CONTEXT_SCENARIOS, {"generated": facts}):
                    reference, _ = store.transfer(case.payee, case.amount, case.id, scenario="generated")
                evidence = json.loads(store.db.execute("SELECT evidence FROM transfers WHERE id = ?", (reference,)).fetchone()["evidence"])
            finally:
                store.db.close()
            mark = ("red: reported" if facts["recipient_account"]["scam_reports_90d"] else
                    "yellow: new to you" if evidence["sender_history"]["first_payment_to_recipient"] else "green: paid before")
            marks[mark, "risky" if case.risk else "ordinary"] += 1
    print("Marks on 160 unseen payments")
    for mark in ("red: reported", "yellow: new to you", "green: paid before"):
        print(f"  {mark:20} risky {marks[mark, 'risky']:3}  ordinary {marks[mark, 'ordinary']:3}")


if __name__ == "__main__":
    shop_sign()
    recipient_marks()
