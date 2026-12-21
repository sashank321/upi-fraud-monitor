"""Test configured and candidate review endpoints on invented evidence only."""

import argparse
from dataclasses import replace
from http.client import HTTPException
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError

from app import load_config
from autonomous_store import AutonomousStore
from hosted_agent import HostedModel
from orchestration import COORDINATOR, PaymentOrchestrator, REVIEW_ASSIGNMENTS
from specialists import SpecialistTeam


def examples():
    with TemporaryDirectory() as directory:
        store = AutonomousStore(Path(directory) / "synthetic.sqlite3")
        routine, _ = store.transfer("canteen", 48500, "routine")
        outlier, _ = store.transfer("canteen", 4500000, "outlier")
        reported, _ = store.transfer("canteen", 47500, "reported", safety_signals=["pay_to_receive"])
        for label, reference, expected, reasons in (
            ("usual purchase", routine, "settle", []),
            ("large deviation from recipient history", outlier, "reverse", ["Amount far exceeds the usual payment"]),
            ("contradictory sender intent", reported, "reverse", store.dialogue(reported)["safety_review"]),
        ):
            screen = {"stage": "screen", "agent": "laya", "decision": "hold", "summary": "Synthetic review fixture.",
                      "assessment": {"risk_reasons": reasons}}
            yield label, store.dialogue(reference), expected, screen


def check(provider, agent, fixture):
    label, case, expected, screen = fixture
    started = time.perf_counter()
    result = {"fixture": label, "model": provider.model, "role": agent, "expected": expected}
    try:
        turn = PaymentOrchestrator.request_assessment(provider, agent, case, [screen], REVIEW_ASSIGNMENTS[agent], 12)
        result.update(decision=turn["decision"], evidence=turn["assessment"]["evidence"], summary=turn["summary"],
                      raw_decision=turn["assessment"].get("raw_choice", turn["decision"]))
    except (OSError, HTTPException, LookupError, ValueError, TypeError, AttributeError, RecursionError) as error:
        result["error"] = f"HTTP {error.code}" if isinstance(error, HTTPError) else type(error).__name__
    result["seconds"] = round(time.perf_counter() - started, 3)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--candidate", action="append", default=[], help="Compare a model available using the configured coordinator key.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.config:
        load_config(args.config)
    coordinator = HostedModel.from_environment()
    if coordinator is None:
        raise RuntimeError("The test requires a configured model endpoint and key.")
    team = SpecialistTeam()
    configured = [(COORDINATOR, coordinator), *team.models.items()]
    candidates = [(COORDINATOR, replace(coordinator, model=model)) for model in args.candidate]
    fixtures = list(examples())
    results = []
    for source, providers in (("configured", configured), ("candidate", candidates)):
        for name, provider in providers:
            for fixture in fixtures:
                result = {"source": source, **check(provider, name, fixture)}
                results.append(result)
                args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
                print(f"{source} {name} · {provider.model} · {result['fixture']} · "
                      f"{result.get('decision', result.get('error'))} · {result['seconds']:.2f}s", flush=True)
                time.sleep(.4)


if __name__ == "__main__":
    main()
