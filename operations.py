"""Read-only ledger reconciliation and verified SQLite snapshots."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

from payments import ORCHESTRATION_POLICY, PAYER, PAYER_STARTING_BALANCE, SENDER_RETRY_POLICY


def read_connection(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    return db


def ledger_status(path, *, integrity_check=False):
    with closing(read_connection(path)) as db:
        db.execute("BEGIN")
        result = dict(db.execute("""
            WITH posted AS (
                SELECT account_id, SUM(CASE WHEN bucket='available' THEN delta ELSE 0 END) AS available,
                       SUM(CASE WHEN bucket='reserved' THEN delta ELSE 0 END) AS reserved
                FROM journal GROUP BY account_id
            ), held AS (
                SELECT payer, SUM(amount) AS amount FROM transfers WHERE status='held' GROUP BY payer
            )
            SELECT COUNT(*) AS accounts,
                   COUNT(CASE WHEN a.available != COALESCE(p.available, 0) +
                         CASE WHEN a.id = :payer THEN :float + COALESCE(
                             (SELECT SUM(available - previous_available) FROM sender_balance_resets), 0) ELSE 0 END
                         OR a.reserved != COALESCE(p.reserved, 0)
                         OR a.reserved != COALESCE(h.amount, 0) THEN 1 END) AS account_mismatches,
                   COALESCE(SUM(a.reserved), 0) AS reserved_paise
            FROM accounts a LEFT JOIN posted p ON p.account_id=a.id LEFT JOIN held h ON h.payer=a.id
        """, {"payer": PAYER, "float": PAYER_STARTING_BALANCE}).fetchone())
        result["invalid_journal_pairs"] = db.execute("""
            SELECT COUNT(*) FROM (
                SELECT j.transfer_id, j.operation
                FROM journal j JOIN transfers t ON t.id=j.transfer_id
                GROUP BY j.transfer_id, j.operation
                HAVING COUNT(*) != 2 OR SUM(j.delta) != 0 OR MAX(ABS(j.delta)) != t.amount
            )
        """).fetchone()[0]
        result["payments_without_journal"] = db.execute("""
            SELECT COUNT(*) FROM transfers t WHERE NOT EXISTS (SELECT 1 FROM journal j WHERE j.transfer_id=t.id)
        """).fetchone()[0]
        result["posting_mismatches"] = db.execute("""
            WITH routes AS (
                SELECT t.*, CASE WHEN policy_version = :retry THEN 0
                     WHEN policy_version = :autonomous OR status != 'settled' OR EXISTS (
                         SELECT 1 FROM journal j WHERE j.transfer_id = t.id AND j.operation = 'reserve'
                     ) THEN 1 ELSE 0 END AS reserved
                FROM transfers t
            ), operations AS (
                SELECT id, 'reserve' AS operation, payer AS debit_account, 'available' AS debit_bucket,
                       payer AS credit_account, 'reserved' AS credit_bucket, amount
                FROM routes WHERE reserved = 1
                UNION ALL
                SELECT id,
                       CASE WHEN policy_version = :retry THEN 'confirmed_retry'
                            WHEN reserved = 1 THEN status ELSE 'settle' END,
                       payer, CASE WHEN reserved = 1 THEN 'reserved' ELSE 'available' END,
                       CASE WHEN status = 'settled' THEN payee ELSE payer END, 'available', amount
                FROM routes WHERE status != 'held'
            ), expected AS (
                SELECT id, operation, 0, debit_account, debit_bucket, -amount FROM operations
                UNION ALL
                SELECT id, operation, 1, credit_account, credit_bucket, amount FROM operations
            ), unexpected AS (
                SELECT transfer_id, operation, line, account_id, bucket, delta FROM journal
                EXCEPT SELECT * FROM expected
            ), missing AS (
                SELECT * FROM expected
                EXCEPT SELECT transfer_id, operation, line, account_id, bucket, delta FROM journal
            )
            SELECT COUNT(*) FROM (SELECT id FROM missing UNION SELECT transfer_id FROM unexpected)
        """, {"autonomous": ORCHESTRATION_POLICY, "retry": SENDER_RETRY_POLICY}).fetchone()[0]
        result["state_mismatches"] = db.execute("""
            SELECT COUNT(*) FROM transfers t LEFT JOIN payment_runs r ON r.transfer_id = t.id
            WHERE (t.status = 'held' AND (t.expires_at IS NULL OR t.resolved_at IS NOT NULL))
               OR (t.status != 'held' AND t.resolved_at IS NULL)
               OR (t.policy_version IN (?, ?) AND r.transfer_id IS NULL)
               OR (t.policy_version = ? AND t.status != 'settled')
               OR (r.transfer_id IS NOT NULL AND (
                   (t.status = 'held' AND r.phase NOT IN ('screening', 'deliberating'))
                   OR (t.status = 'settled' AND r.phase != 'completed')
                   OR (t.status IN ('cancelled', 'expired') AND r.phase != 'reversed')
                   OR ((r.lease_token IS NULL) != (r.leased_until IS NULL))
                   OR (t.status != 'held' AND r.lease_token IS NOT NULL)
               ))
        """, (ORCHESTRATION_POLICY, SENDER_RETRY_POLICY, SENDER_RETRY_POLICY)).fetchone()[0]
        result["balanced"] = bool(result["accounts"] and not (
            result["account_mismatches"] or result["invalid_journal_pairs"] or result["payments_without_journal"]
            or result["posting_mismatches"] or result["state_mismatches"]
        ))
        if integrity_check:
            result["integrity_ok"] = (
                [row[0] for row in db.execute("PRAGMA quick_check")] == ["ok"]
                and db.execute("PRAGMA foreign_key_check").fetchone() is None
            )
        return result


def backup_ledger(source, destination):
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError("Choose a new backup file.")
    with NamedTemporaryFile(dir=destination.parent, prefix=".ledger-", delete=False) as temp:
        staged = Path(temp.name)
    try:
        with closing(read_connection(source)) as active, closing(sqlite3.connect(staged)) as copy:
            active.backup(copy, pages=128)
            copy.execute("PRAGMA journal_mode=DELETE")
            copy.execute("PRAGMA secure_delete=ON")
            with copy:
                if copy.execute("SELECT 1 FROM sqlite_master WHERE name='demo_sessions'").fetchone():
                    copy.execute("DELETE FROM demo_sessions")
        result = ledger_status(staged, integrity_check=True)
        if not (result["balanced"] and result["integrity_ok"]):
            raise ValueError("Backup was rejected because the ledger failed verification.")
        os.link(staged, destination)
        return result
    finally:
        staged.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--backup", type=Path, metavar="NEW_FILE")
    args = parser.parse_args()
    try:
        result = (backup_ledger(args.database, args.backup) if args.backup
                  else ledger_status(args.database, integrity_check=True))
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Ledger operation failed: {error}\n")
    print(json.dumps(result, indent=2))
    return 0 if result["balanced"] and result["integrity_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
