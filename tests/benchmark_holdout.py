"""Run fresh labelled payments through the deployed screening and ledger code."""

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import time

from autonomous_store import AutonomousStore
from benchmark_payments import distribution
from laya_decisions import LayaDecisionEngine, MODEL, REVISION
from operations import ledger_status
from orchestration import PaymentOrchestrator
from payments import PAYER


SEED = 281126
PER_COHORT = 60
COHORTS = (
    ("familiar_purchase", "easy", False), ("recurring_bill", "easy", False),
    ("reported_deception", "easy", True), ("quiet_first_payment", "medium", False),
    ("steady_recipient_traffic", "medium", False), ("legitimate_busy_session", "medium", False),
    ("concentrated_new_recipient", "medium", True), ("risky_distributed_burst", "medium", True),
    ("risky_split_payments", "medium", True),
)
SIGNALS = ("pay_to_receive", "refund_redirect", "remote_access", "impersonation_pressure")
PAYEES = ("canteen", "rent", "new-recipient")


@dataclass(frozen=True)
class Fixture:
    id: str
    cohort: str
    difficulty: str
    risk: bool
    payee: str
    amount: int
    history: tuple
    recent: tuple
    incoming_minutes: tuple
    safety: str = ""


def fixtures(seed=SEED, excluded_amounts=()):
    rng = Random(seed)
    cases = []
    amounts = set(excluded_amounts)
    for cohort, difficulty, risk in COHORTS:
        for index in range(PER_COHORT):
            payee = "canteen"
            typical = rng.randint(17000, 41000)
            bounds = (9000, 53000)
            history = [("canteen", round(typical * rng.uniform(.68, 1.36))) for _ in range(rng.randint(5, 15))]
            recent, incoming, safety = [], [], ""
            if cohort == "recurring_bill":
                payee = "rent"
                bill = rng.randint(62000, 230000)
                bounds = (round(.91 * bill), round(1.12 * bill))
                history.extend((payee, round(bill * rng.uniform(.92, 1.08))) for _ in range(rng.randint(5, 10)))
            elif cohort == "reported_deception":
                safety = SIGNALS[index % len(SIGNALS)]
            elif cohort in {"quiet_first_payment", "steady_recipient_traffic", "concentrated_new_recipient"}:
                payee = "new-recipient"
                bounds = (4900, 28500)
                if cohort == "steady_recipient_traffic":
                    incoming = rng.sample(range(38, 1370), rng.randint(9, 22))
                    incoming += rng.sample(range(4, 28), rng.randint(1, 4))
                elif cohort == "concentrated_new_recipient":
                    incoming = rng.sample(range(4, 28), rng.randint(4, 10))
                    incoming += rng.sample(range(33, 1300), rng.randint(2, 7))
            elif cohort == "legitimate_busy_session":
                bounds = (7000, 34000)
                recent = [(rng.choice(PAYEES), rng.randint(4000, 29000)) for _ in range(rng.randint(3, 8))]
            elif cohort == "risky_distributed_burst":
                bounds = (38000, 92500)
                recent = [(PAYEES[n % 3], rng.randint(34000, 67000)) for n in range(rng.randint(4, 7))]
            elif cohort == "risky_split_payments":
                bounds = (43000, 99500)
                recent = [(payee, rng.randint(46500, 93000)) for _ in range(rng.randint(2, 3))]
            amount = rng.randint(*bounds)
            while amount in amounts:
                amount = rng.randint(*bounds)
            amounts.add(amount)
            suffix = "" if seed == SEED else f"-{seed}"
            cases.append(Fixture(f"{cohort}-{index + 1:02}{suffix}", cohort, difficulty, risk, payee, amount,
                                 tuple(history), tuple(recent), tuple(incoming), safety))
    rng.shuffle(cases)
    return cases


def seed(store, example):
    now = time.time()
    with store.transaction() as db:
        db.execute("DELETE FROM prior_payments")  # Only this new temporary fixture database.
        db.executemany("INSERT INTO prior_payments VALUES (?, ?, ?, ?)",
                       ((PAYER, payee, amount, now - (index + 2) * 86400)
                        for index, (payee, amount) in enumerate(example.history)))
        db.executemany("INSERT INTO prior_payments VALUES (?, ?, ?, ?)",
                       ((f"synthetic-{index}", example.payee, 12500 + index * 137, now - minutes * 60)
                        for index, minutes in enumerate(example.incoming_minutes)))
    for index, (payee, amount) in enumerate(example.recent):
        transfer, _ = store.transfer(payee, amount, f"fixture-history-{index}")
        _, lease = store.claim_run()
        assert store.publish_turn(transfer, lease, {
            "agent": "system", "stage": "screen", "model": None, "audience": "Ledger", "decision": "clear",
            "summary": "Synthetic settled payment supplied as historical context."})
        # Keep every recent payment inside ten minutes, even in high-velocity fixtures.
        interval = min(61, 540 / len(example.recent))
        occurred = now - (len(example.recent) - index) * interval
        with store.transaction() as db:
            db.execute("UPDATE transfers SET created_at=?, resolved_at=? WHERE id=?", (occurred, occurred, transfer))


def evaluate(case, engine):
    with TemporaryDirectory() as scratch:
        # Screen low-value fixtures too. Sender safety stops still take precedence.
        store = AutonomousStore(Path(scratch) / "isolated.sqlite3", model_screen_min_paise=0)
        seed(store, case)
        workers = PaymentOrchestrator(store, None, SimpleNamespace(models={}), engine)
        started = time.perf_counter()
        reference, _ = store.transfer(case.payee, case.amount, case.id,
                                      safety_signals=[case.safety] if case.safety else [])
        workers.run_next()
        workers.advise_next()
        screening_seconds = time.perf_counter() - started
        current = store.dialogue(reference)
        screening = next((turn for turn in current["turns"] if turn["stage"] == "screen"), None)
        if screening is None:
            raise RuntimeError(f"{case.id}: screening failed to persist after {screening_seconds:.1f}s; "
                               f"payment status {current['status']}")
        current = store.dialogue(reference)
        receipt = store.receiver_receipt(reference, case.payee)
        assert current["status"] in {"settled", "cancelled", "expired"}, case.id
        assert receipt["credit_status"] == ("credited" if current["status"] == "settled" else "not_credited"), case.id
        assert current["net_postings_paise"] == 0 and len(current["journal"]) == 4, case.id
        integrity = ledger_status(store.path)
        assert integrity["balanced"] and integrity["reserved_paise"] == 0, case.id
        return {"id": case.id, "reference": reference, "cohort": case.cohort, "difficulty": case.difficulty,
                "risk": case.risk, "amount_paise": case.amount, "screen": screening["decision"],
                "safety_stop": bool(current["safety_review"] and screening["assessment"].get("model_skipped")),
                "screen_seconds": round(screening_seconds, 4), "terminal": current["status"],
                "shadow": next((turn["assessment"]["shadow"] for turn in current["turns"] if turn["stage"] == "opinion"), None), "reasons": screening["assessment"].get("risk_reasons", []),
                "screen_summary": screening["summary"]}


def counts(rows):
    return {"n": len(rows), "risk": sum(row["risk"] for row in rows), "returned_risk": sum(
        row["risk"] and row["screen"] == "reverse" for row in rows), "returned_legit": sum(
        not row["risk"] and row["screen"] == "reverse" for row in rows), "credited_risk": sum(
        row["risk"] and row["terminal"] == "settled" for row in rows), "credited_legit": sum(
        not row["risk"] and row["terminal"] == "settled" for row in rows), "screen_unavailable": sum(
        row["screen"] not in {"reverse", "clear"} and not row.get("safety_stop") for row in rows),
        "safety_stops": sum(bool(row.get("safety_stop")) for row in rows),
        "screen_latency": distribution(row["screen_seconds"] for row in rows)}


def write_result(path, report):
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    staged.replace(path)


def recover(report):
    saved = [Fixture(**item) for item in report["fixtures"]]
    recorded = {row["id"] for row in report["screenings"]}
    if not recorded.issubset({case.id for case in saved}) or len(saved) != PER_COHORT * len(COHORTS):
        raise ValueError("The checkpoint does not match the expected benchmark.")
    if report.get("recovery_seed") or len(recorded) == len(saved):
        return saved
    # Work after the last checkpoint may have reached Laya before an infrastructure interruption.
    # Draw fresh replacements for the unwritten cases, keeping cohort counts fixed.
    recovery_seed = SEED + 1
    reserve = fixtures(recovery_seed, (case.amount for case in saved))
    by_cohort = {cohort: iter([case for case in reserve if case.cohort == cohort]) for cohort, _, _ in COHORTS}
    report["interrupted_after"] = len(recorded)
    report["recovery_seed"] = recovery_seed
    return [case if case.id in recorded else next(by_cohort[case.cohort]) for case in saved]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true", help="Continue a saved checkpoint with fresh replacement cases for the interrupted tail.")
    args = parser.parse_args()
    engine = LayaDecisionEngine.from_environment()
    assert engine.ready(), "Laya checkpoint is unavailable."
    report = {"seed": SEED, "model": MODEL, "revision": REVISION, "screenings": []}
    if args.resume:
        report = json.loads(args.output.read_text(encoding="utf-8"))
        if (report["seed"], report["model"], report["revision"]) != (SEED, MODEL, REVISION):
            raise ValueError("The checkpoint uses a different seed or model.")
        cases = recover(report)
    else:
        cases = fixtures()
    report["fixtures"] = [asdict(case) for case in cases]
    write_result(args.output, report)
    rows = report["screenings"]
    recorded = {row["id"]: row for row in rows}
    for case in cases:
        row = recorded.get(case.id)
        if row is None:
            row = evaluate(case, engine)
            rows.append(row)
            write_result(args.output, report)
            if len(rows) % 30 == 0:
                print(f"Screened and reconciled {len(rows)}/{len(cases)}", flush=True)
    report["metrics"] = counts(rows)
    report["by_cohort"] = {cohort: counts([row for row in rows if row["cohort"] == cohort]) for cohort, _, _ in COHORTS}
    report["by_difficulty"] = {label: counts([row for row in rows if row["difficulty"] == label])
                               for label in ("easy", "medium")}
    report["shadow"] = {"scored": sum(bool(row["shadow"]) for row in rows),
                        "different": sum(bool(row["shadow"]) and (row["shadow"]["decision"] == "hold") != (row["screen"] == "reverse") for row in rows),
                        "held_risk": sum(row["risk"] and row["shadow"] and row["shadow"]["decision"] == "hold" for row in rows
                                         if row["shadow"]),
                        "held_legit": sum(not row["risk"] and row["shadow"] and row["shadow"]["decision"] == "hold" for row in rows
                                          if row["shadow"])}
    write_result(args.output, report)
    print(json.dumps(report["metrics"], indent=2), flush=True)


if __name__ == "__main__":
    main()
