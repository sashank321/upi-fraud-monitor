"""Run from the project root with python tests/replay_payments.py. No provider or demo data."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from autonomous_store import AutonomousStore
from laya_decisions import LayaDecisionEngine
from operations import ledger_status
from orchestration import COORDINATOR, PaymentOrchestrator, REVIEW_ORDER
from test_autonomy import LayaTransport, Provider


def replay(name, amount, screen="clear", vote="settle", report=False, retry=False):
    with TemporaryDirectory() as folder:
        store = AutonomousStore(Path(folder) / "isolated.db")
        transport = LayaTransport("settle", screen)
        agents = {agent: Provider(agent, lambda _: "settle" if vote == "offline" else vote) for agent in REVIEW_ORDER}
        if vote == "offline":
            def outage(_):
                raise TimeoutError()
            for agent in agents.values():
                agent.reply = outage
        worker = PaymentOrchestrator(store, agents[COORDINATOR], SimpleNamespace(models=agents),
                                     LayaDecisionEngine())
        reference, _ = store.transfer("canteen", amount, "first",
                                      safety_signals=["pay_to_receive"] if report else [])
        with patch("laya_decisions.build_opener", return_value=transport):
            worker.run_next("screening")
            worker.run_next("deliberating")
            if retry:
                reference, _ = store.retry_reversed(reference, "canteen", amount, True, "sender")
                worker.run_next("screening")
                worker.run_next("deliberating")
        state = store.dialogue(reference)
        check = ledger_status(store.path)
        assert check["balanced"] and not check["reserved_paise"]
        print(f"{name:22} {state['status']:10} {len(transport.inputs):5} "
              f"{sum(len(p.inputs) for p in agents.values()):6} "
              f"{store.receiver_receipt(reference, 'canteen')['credit_status']}")


if __name__ == "__main__":
    print("Scenario               Outcome     Laya Hosted Receiver")
    replay("Tea INR 40", 4000)
    replay("Lunch INR 450", 45000)
    replay("Refund request INR 450", 45000, report=True)
    replay("No majority INR 45000", 4500000, "hold", "reverse")
    replay("Outage INR 450", 45000, "hold", "offline")
    replay("Retry pair INR 45000", 4500000, "hold", "reverse", retry=True)
