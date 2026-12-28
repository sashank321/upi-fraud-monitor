"""AI opinions that bank staff ask for. They are stored beside a case and never touch money.

Fixed rules decide every payment. On 80 unseen payments the six reviewers were right 67 times and a simple rule 66 times, so waiting
for them delayed people without protecting them. See docs/PIPELINE-COMPARISON.md.
"""
import json
import time
from uuid import uuid4

from payments import PaymentError

LEASE_SECONDS = 150
MAX_WAITING = 3  # Each opinion makes six paid requests.
SCHEMA = """
CREATE TABLE IF NOT EXISTS second_opinions (
    transfer_id TEXT PRIMARY KEY REFERENCES payment_runs(transfer_id), requested_by TEXT NOT NULL, requested_at REAL NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('waiting', 'complete', 'incomplete')), lease_token TEXT, leased_until REAL, finished_at REAL);
"""


def install(db):
    db.execute(SCHEMA)


def request(store, transfer_id, actor):
    with store.transaction() as db:
        now = time.time()
        run = db.execute("SELECT phase FROM payment_runs WHERE transfer_id = ?", (transfer_id,)).fetchone()
        if run is None:
            raise PaymentError("Case not found.", 404)
        if run["phase"] == "screening":
            raise PaymentError("The rules are still checking this payment. Try again in a few seconds.", 409)
        existing = db.execute("SELECT status FROM second_opinions WHERE transfer_id = ?", (transfer_id,)).fetchone()
        if existing and existing["status"] != "incomplete":
            return  # Already asked. A double click must not pay twice.
        reviewed = db.execute("SELECT COUNT(*) FROM payment_turns WHERE transfer_id = ? AND stage = 'review'", (transfer_id,)).fetchone()[0]
        if reviewed and not existing:
            raise PaymentError("The reviewers already assessed this older payment.", 409)
        if db.execute("SELECT COUNT(*) FROM second_opinions WHERE status = 'waiting'").fetchone()[0] >= MAX_WAITING:
            raise PaymentError("The reviewers are busy with other cases. Try again in a minute.", 429)
        # Later reviewers read earlier ones, so everything after a missing answer is asked again.
        db.execute("""DELETE FROM payment_turns WHERE transfer_id = ?1 AND stage = 'review' AND sequence >=
                      (SELECT MIN(sequence) FROM payment_turns WHERE transfer_id = ?1 AND stage = 'review' AND decision = 'unavailable')""", (transfer_id,))
        db.execute("INSERT OR REPLACE INTO second_opinions(transfer_id, requested_by, requested_at, status) VALUES (?, ?, ?, 'waiting')",
                   (transfer_id, actor, now))


def claim(store):
    with store.transaction() as db:
        now = time.time()
        row = db.execute("""SELECT transfer_id FROM second_opinions WHERE status = 'waiting' AND (leased_until IS NULL OR leased_until <= ?)
                            ORDER BY requested_at LIMIT 1""", (now,)).fetchone()
        if row is None:
            return None
        token = uuid4().hex
        db.execute("UPDATE second_opinions SET lease_token = ?, leased_until = ? WHERE transfer_id = ?", (token, now + LEASE_SECONDS, row["transfer_id"]))
        return row["transfer_id"], token


def record_laya(store, transfer_id, turn):
    """Keep the local model's opinion and risk estimate beside a payment that the rules already decided."""
    assessment = turn["assessment"]
    with store.transaction() as db:
        store.insert_turn(db, transfer_id, {**turn, "stage": "opinion", "audience": "Bank staff", "decision": assessment["raw_choice"]}, time.time())
        db.execute("UPDATE transfers SET evidence = json_set(evidence, '$.risk', json(?)) WHERE id = ?", (json.dumps(assessment.get("risk")), transfer_id))


def owned(db, transfer_id, token):
    return db.execute("SELECT 1 FROM second_opinions WHERE transfer_id = ? AND lease_token = ? AND status = 'waiting'", (transfer_id, token)).fetchone()


def add(store, transfer_id, token, turn):
    """Save one reviewer's words. This is the only thing a reviewer can write."""
    if turn["stage"] != "review" or turn["decision"] not in {"settle", "reverse", "uncertain", "unavailable"}:
        raise ValueError("Only a reviewer's opinion can be saved here.")
    with store.transaction() as db:
        if not owned(db, transfer_id, token):
            return False
        store.insert_turn(db, transfer_id, turn, time.time())
        return True


def finish(store, transfer_id, token, expected):
    with store.transaction() as db:
        if not owned(db, transfer_id, token):
            return
        valid = db.execute("SELECT COUNT(*) FROM payment_turns WHERE transfer_id = ? AND stage = 'review' AND decision != 'unavailable'", (transfer_id,)).fetchone()[0]
        db.execute("UPDATE second_opinions SET status = ?, finished_at = ?, lease_token = NULL, leased_until = NULL WHERE transfer_id = ?",
                   ("complete" if valid >= expected else "incomplete", time.time(), transfer_id))


def state(store, transfer_id):
    with store.connection() as db:
        row = db.execute("SELECT status, requested_by, requested_at, finished_at FROM second_opinions WHERE transfer_id = ?", (transfer_id,)).fetchone()
    return dict(row) if row else None
