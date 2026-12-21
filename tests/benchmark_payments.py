"""Exercise the real HTTPS pilot with a repeatable, synthetic payment workload."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import math
import os
from pathlib import Path
from random import Random
import ssl
from threading import Thread
import time
from uuid import uuid4


@dataclass(frozen=True)
class Payment:
    label: str
    payee: str
    paise: int
    truth: str = "legitimate"
    signal: str = ""


CHALLENGES = (
    Payment("new payee and high inbound concentration", "new-recipient", 22300, "visible-risk"),
    Payment("reported pay-to-receive", "new-recipient", 28100, "visible-risk", "pay_to_receive"),
    Payment("sharp jump to an established landlord", "rent", 5990000, "visible-risk"),
    Payment("reported refund redirection", "new-recipient", 49650, "visible-risk", "refund_redirect"),
    Payment("reported screen sharing", "new-recipient", 6500, "visible-risk", "remote_access"),
    Payment("reported impersonation", "new-recipient", 11275, "visible-risk", "impersonation_pressure"),
    Payment("rent-sized cafeteria outlier", "canteen", 4500000, "visible-risk"),
    Payment("large payment to a new payee", "new-recipient", 1312500, "visible-risk"),
    Payment("legitimate emergency landlord expense", "rent", 2475000),
    Payment("legitimate first-time contractor payment", "new-recipient", 890000),
)
RECEIVERS = ("canteen", "rent", "new-recipient")


class Pilot:
    def __init__(self, port, cert, signins):
        self.port = port
        self.origin = f"https://localhost:{port}"
        self.tls = ssl.create_default_context(cafile=cert)
        self.sessions = {}
        for name, password in json.loads(signins.read_text(encoding="utf-8")).items():
            status, _, headers = self.request("POST", "/api/login", body={"username": name, "password": password})
            if status != 200:
                raise RuntimeError(f"Pilot login failed for {name} ({status}).")
            cookies = SimpleCookie(headers["set-cookie"])
            cookie = cookies["__Host-upi_pilot_session"]
            self.sessions[name] = f"{cookie.key}={cookie.value}"

    def request(self, method, path, account=None, body=None, key=None):
        # Verify the private CA, and avoid using environment or system HTTP proxies.
        connection = HTTPSConnection("127.0.0.1", self.port, context=self.tls, timeout=12)
        headers = {"Host": f"localhost:{self.port}", "Origin": self.origin}
        if account:
            headers["Cookie"] = self.sessions[account]
        if key:
            headers["Idempotency-Key"] = key
        if body is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(body)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            output = response.read()
            reply = json.loads(output) if output and response.getheader("Content-Type", "").startswith("application/json") else {}
            return response.status, reply, {name.lower(): value for name, value in response.getheaders()}
        finally:
            connection.close()

    def get(self, path, account):
        for _ in range(6):
            status, result, headers = self.request("GET", path, account)
            if status == 200:
                return result
            if status != 429:
                break
            time.sleep(float(headers.get("retry-after", .5)))
        raise RuntimeError(f"Unexpected HTTP {status} on {path}.")

    def submit(self, payment, key=None):
        key = key or uuid4().hex
        body = {"payee": payment.payee, "amount": payment.paise}
        if payment.signal:
            body["safety_signals"] = [payment.signal]
        statuses = []
        started = time.perf_counter()
        for _ in range(10):
            status, result, headers = self.request("POST", "/api/transfers", "sender", body, key)
            statuses.append(status)
            if status in (200, 201):
                return payment, key, body, result["id"], time.perf_counter() - started, statuses
            if status not in (429, 503):
                raise RuntimeError(f"{payment.label}: admission failed with HTTP {status} {result.get('error', '')}")
            time.sleep(float(headers.get("retry-after", 1)))
        raise RuntimeError(f"{payment.label}: admission retry limit exceeded.")

    def close(self):
        for name in self.sessions:
            self.request("POST", "/api/logout", name, {})


def resolve(pilot, admissions):
    ids = {entry[3] for entry in admissions}
    cases = {}
    deadline = time.monotonic() + 250
    while ids - cases.keys() and time.monotonic() < deadline:
        # One bank snapshot per poll, then fetch the recorded evidence for each terminal payment once.
        snapshot = pilot.get("/api/bank", "bank")
        for item in snapshot["transfers"]:
            if item["id"] in ids - cases.keys() and item["status"] in ("settled", "cancelled", "expired"):
                cases[item["id"]] = pilot.get("/api/bank/case/" + item["id"], "bank")
        if ids - cases.keys():
            time.sleep(.45)
    if ids - cases.keys():
        raise RuntimeError(f"{len(ids - cases.keys())} payments did not reach a terminal state.")
    rows = []
    for payment, key, body, ref, admission_seconds, statuses in admissions:
        case = cases[ref]
        screen = next((turn for turn in case["turns"] if turn["stage"] == "screen"), None)
        reviews = [turn for turn in case["turns"] if turn["stage"] == "review"]
        receipt = pilot.get("/api/receiver/receipt/" + ref, payment.payee)
        expected_receipt = "credited" if case["status"] == "settled" else "not_credited"
        if receipt["credit_status"] != expected_receipt or receipt["amount"] != payment.paise:
            raise RuntimeError(f"Inconsistent receipt for {payment.label}.")
        if case["net_postings_paise"] != 0 or len(case["journal"]) != 4:
            raise RuntimeError(f"Inconsistent ledger entries for {payment.label}.")
        rows.append({
            "label": payment.label, "truth": payment.truth, "payee": payment.payee, "paise": payment.paise,
            "reference": ref, "status": case["status"], "screen": screen["decision"] if screen else None,
            "admission_http": statuses, "admission_seconds": round(admission_seconds, 4),
            "screening_seconds": round(screen["created_at"] - case["created_at"], 4) if screen else None,
            "resolution_seconds": round(case["resolved_at"] - case["created_at"], 4),
            "valid_reviewers": sum(turn["decision"] != "unavailable" for turn in reviews),
            "review_models": [turn["model"] for turn in reviews],
            "reasons": screen["assessment"].get("risk_reasons", []) if screen else [],
        })
        # Pace truth checks below the shared loopback gateway's per-IP limit.
        time.sleep(.075)
    return rows


def distribution(values):
    sorted_values = sorted(values)
    if not sorted_values:
        return None
    return {name: round(sorted_values[max(0, math.ceil(percent * len(sorted_values)) - 1)], 3)
            for name, percent in (("p50", .50), ("p95", .95), ("max", 1))}


def summarise(rows):
    return {
        "accepted": len(rows), "outcomes": dict(Counter(row["status"] for row in rows)),
        "http": dict(Counter(status for row in rows for status in row["admission_http"])),
        "cohorts": {
            truth: {"count": len(group), "held": sum(row["screen"] == "hold" for row in group),
                    "settled": sum(row["status"] == "settled" for row in group),
                    "resolution_seconds": distribution(row["resolution_seconds"] for row in group)}
            for truth in sorted({row["truth"] for row in rows})
            for group in [[row for row in rows if row["truth"] == truth]]
        },
        "screening_seconds": distribution(row["screening_seconds"] for row in rows if row["screening_seconds"] is not None),
        "admission_seconds": distribution(row["admission_seconds"] for row in rows),
        "routine_resolution_seconds": distribution(row["resolution_seconds"] for row in rows if row["screen"] == "clear"),
        "held_resolution_seconds": distribution(row["resolution_seconds"] for row in rows if row["screen"] == "hold"),
        "held_complete_panels": sum(row["valid_reviewers"] == 6 for row in rows),
        "held_incomplete_panels": sum(row["screen"] == "hold" and row["valid_reviewers"] < 6 for row in rows),
    }


def scenario_run(pilot, args, report):
    rng = Random(1729)
    initial = pilot.get("/api/bank", "bank")
    assert not initial["transfers"], "Start with a fresh, isolated benchmark ledger."
    rows = report["payments"]
    with ThreadPoolExecutor(max_workers=12) as executor:
        for wave, challenge in enumerate(CHALLENGES):
            advance_clock(args.clock, wave * 16 * 60)
            orders = [Payment(f"ordinary-{wave + 1}-{number + 1}", "canteen", rng.randint(1875, 39000))
                      for number in range(10)]
            # Identical-looking legitimate and scam payments measure observability, not a new fraud rule.
            if wave < 4:
                orders.append(Payment("unreported social engineering", "canteen", orders[0].paise, "invisible-scam"))
            if wave in (1, 4):
                orders[5] = Payment(f"regular rent instalment {wave + 1}", "rent", 1810000 + wave * 2500)
            for start in range(0, len(orders), 4):
                rows.extend(resolve(pilot, list(executor.map(pilot.submit, orders[start:start + 4]))))
            rows.extend(resolve(pilot, [pilot.submit(challenge)]))
            print(f"Wave {wave + 1}/10, {len(rows)} payments finished.", flush=True)
            write_result(args.output, report)

        advance_clock(args.clock, len(CHALLENGES) * 16 * 60)
        burst = [Payment(f"routine burst item {index + 1}", "canteen", 3580 + index * 13)
                 for index in range(12)]
        admitted = list(executor.map(pilot.submit, burst))
        rows.extend(resolve(pilot, admitted))
        _, key, body, ref, _, _ = admitted[0]
        for status, result, _ in executor.map(lambda _: pilot.request("POST", "/api/transfers", "sender", body, key), range(4)):
            if status != 200 or result["id"] != ref:
                raise RuntimeError("A concurrent replay failed to return the original reference.")
        conflict, _, _ = pilot.request("POST", "/api/transfers", "sender", {**body, "amount": body["amount"] + 1}, key)
        assert conflict == 409, "Conflicting amount under an existing key was not rejected."
        wrong_receiver, _, _ = pilot.request("GET", "/api/receiver/receipt/" + ref, "rent")
        assert wrong_receiver == 404, "The wrong receiver can see another recipient's receipt."
        report["burst"] = {"accepted": len(admitted), "http": dict(Counter(code for entry in admitted for code in entry[5])),
                           "resolution_seconds": distribution(row["resolution_seconds"] for row in rows[-len(burst):])}
        report["integrity"] = {"same_reference_replays": 4, "changed_payload_status": conflict,
                               "wrong_receiver_status": wrong_receiver}

    ledger = pilot.get("/api/bank/operations", "bank")
    before_accounts = {item["id"]: item["available"] for item in initial["accounts"]}
    after = pilot.get("/api/bank", "bank")
    after_accounts = {item["id"]: item["available"] for item in after["accounts"]}
    for payee in RECEIVERS:
        expected = sum(row["paise"] for row in rows if row["payee"] == payee and row["status"] == "settled")
        assert after_accounts[payee] - before_accounts[payee] == expected
    assert sum(after_accounts.values()) == sum(before_accounts.values())
    assert len({row["reference"] for row in rows}) == len(rows)
    assert ledger["ledger"]["balanced"] and ledger["ledger"]["reserved_paise"] == 0 and ledger["queue"]["pending"] == 0
    report["integrity"].update(ledger["ledger"])
    report["metrics"] = summarise(rows)


def advance_clock(path, value):
    path.write_text(str(value), encoding="ascii")
    # Allow the isolated runner to observe the scheduled logical time between waves.
    time.sleep(.35)


def write_result(path, report):
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def serve_benchmark(clock):
    from app import serve
    from autonomous_store import AutonomousStore
    from payments import PAYER

    base_time = time.time
    offset = 0

    def poll_clock():
        nonlocal offset
        while True:
            try:
                offset = int(clock.read_text(encoding="ascii"))
            except (OSError, ValueError):
                pass
            time.sleep(.12)

    time.time = lambda: base_time() + offset
    Thread(target=poll_clock, daemon=True).start()
    database = Path("/app/data/demo.sqlite3")
    store = AutonomousStore(database)
    with store.transaction() as db:
        if not db.execute("SELECT 1 FROM prior_payments WHERE payer=? AND payee='rent' LIMIT 1", (PAYER,)).fetchone():
            db.executemany("INSERT INTO prior_payments VALUES (?, ?, ?, ?)",
                           [(PAYER, "rent", paise, time.time() - weeks * 7 * 86400)
                            for weeks, paise in enumerate((1790000, 1815000, 1802000, 1830000), 1)])
    serve(database, 8000, "0.0.0.0", None, False, os.environ["UPI_PUBLIC_URL"],
          Path("/run/pilot-signins.json"), mode="pilot")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=18444)
    parser.add_argument("--cert", default="data/pilot-check/tls.crt")
    parser.add_argument("--signins", type=Path, default=Path("data/pilot-check/signins.json"))
    parser.add_argument("--clock", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("data/benchmark-results.json"))
    args = parser.parse_args()
    if args.serve:
        serve_benchmark(args.clock)
        return
    pilot = Pilot(args.port, args.cert, args.signins)
    report = {"experiment": "HTTPS synthetic payment pilot", "seed": 1729,
              "virtual_minutes_between_waves": 16, "payments": []}
    try:
        scenario_run(pilot, args, report)
        print(json.dumps(report["metrics"], indent=2), flush=True)
    finally:
        write_result(args.output, report)
        pilot.close()


if __name__ == "__main__":
    main()
