"""Run the real screening model on isolated, labelled simulation scenarios.

Run from the project root with PYTHONPATH set to the root and Laya running,
or pipe this script into python in the running upi-monitor container.
"""

import json
import time
from dataclasses import dataclass
from tempfile import TemporaryDirectory

from autonomous_store import AutonomousStore
from laya_decisions import LayaDecisionEngine
from payments import PAYER


@dataclass(frozen=True)
class Scenario:
    name: str
    payee: str
    paise: int
    expected: str
    history: tuple = ()
    recent: tuple = ()
    safety_signals: tuple = ()
    spread_inbound: bool = False


MONTHLY_RENT = (1790000, 1830000, 1875000, 1810000)

CASES = (
    Scenario("canteen small purchase", "canteen", 3725, "clear"),
    Scenario("canteen usual purchase", "canteen", 28670, "clear"),
    Scenario("canteen moderately larger purchase", "canteen", 87540, "clear"),
    Scenario("small first payment on quiet history", "rent", 5750, "clear"),
    Scenario("ordinary first payment below sender median", "rent", 21900, "clear"),
    Scenario("recurring rent with a small increase", "rent", 1867000, "clear", history=MONTHLY_RENT),
    Scenario("recurring rent with a small decrease", "rent", 1743500, "clear", history=MONTHLY_RENT),
    Scenario("45,000 rupees for an established high rent", "rent", 4500000, "clear",
             history=(4420000, 4500000, 4480000, 4550000)),
    Scenario("same 45,000 rupees at the canteen", "canteen", 4500000, "hold"),
    Scenario("several small purchases without a spend spike", "canteen", 17700, "clear",
             recent=(("canteen", 4000),) * 5),
    Scenario("canteen receives rent-sized outlier", "canteen", 1867000, "hold"),
    Scenario("medium absolute value but large relative outlier", "canteen", 405000, "hold"),
    Scenario("large first payment", "rent", 1312500, "hold"),
    Scenario("new recipient with an incoming burst", "new-recipient", 21900, "hold"),
    Scenario("established rent amount jumps sharply", "rent", 6123500, "hold", history=MONTHLY_RENT),
    Scenario("concentrated spending split across several payments", "canteen", 89500, "hold",
             recent=(("canteen", 79000), ("canteen", 83000), ("canteen", 84500))),
    Scenario("rapid high spend spread across recipients", "canteen", 37500, "hold",
             recent=(("rent", 135000), ("new-recipient", 125000), ("rent", 130000),
                     ("new-recipient", 140000), ("rent", 120000))),
    Scenario("small followed by another ordinary purchase", "canteen", 28670, "clear", recent=(("canteen", 1000),)),
    Scenario("small attempt followed by a large relative jump", "canteen", 155000, "hold", recent=(("canteen", 1000),)),
    Scenario("new payee with incoming traffic spread over the day", "rent", 19900, "clear", spread_inbound=True),
    Scenario("modest payment supposedly unlocks a refund", "canteen", 28900, "hold", safety_signals=("pay_to_receive",)),
    Scenario("unexpected credit redirected to a different ID", "canteen", 49650, "hold", safety_signals=("refund_redirect",)),
    Scenario("support requests screen sharing while paying", "canteen", 6500, "hold", safety_signals=("remote_access",)),
    Scenario("impersonator demands an immediate payment", "canteen", 6500, "hold", safety_signals=("impersonation_pressure",)),
)


def evaluate(engine):
    errors = []
    for case in CASES:
        with TemporaryDirectory() as folder:
            store = AutonomousStore(folder + "/screening.sqlite3", model_screen_min_paise=0)
            if case.history:
                with store.transaction() as db:
                    db.executemany(
                        "INSERT INTO prior_payments VALUES (?, ?, ?, ?)",
                        [(PAYER, case.payee, paise, time.time() - days * 86400)
                         for days, paise in enumerate(case.history, start=1)],
                    )
            if case.spread_inbound:
                with store.transaction() as db:
                    db.executemany("INSERT INTO prior_payments VALUES (?, ?, ?, ?)",
                                   [(f"sim-payer-{hour}", case.payee, 23000, time.time() - hour * 3600)
                                    for hour in range(1, 11)])
            for index, (payee, paise) in enumerate(case.recent):
                store.transfer(payee, paise, f"recent-{index}")
            transfer_id, _ = store.transfer(case.payee, case.paise, "target", safety_signals=list(case.safety_signals))
            decision = engine.decide("screen", store.dialogue(transfer_id), [], 12)
            actual = decision["decision"]
            print(json.dumps({"scenario": case.name, "expected": case.expected, "actual": actual,
                              "probabilities": decision["assessment"]["probabilities"],
                              "signals": decision["assessment"]["risk_reasons"]}), flush=True)
            if actual != case.expected:
                errors.append(case.name)
    print(f"Matched {len(CASES) - len(errors)}/{len(CASES)} labelled simulation cases.", flush=True)
    return errors


if __name__ == "__main__":
    if evaluate(LayaDecisionEngine.from_environment()):
        raise SystemExit(1)
