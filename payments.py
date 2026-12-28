from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from statistics import median
import time
from uuid import uuid4

SCENARIOS = (
    {"id": "routine", "title": "Routine payment", "payee": "canteen", "amount": 45000},
    {"id": "suspicious", "title": "Unfamiliar recipient", "payee": "new-recipient", "amount": 1850000},
    {"id": "legitimate", "title": "First rent payment", "payee": "rent", "amount": 1800000},
)
PAYER = "demo-payer"
PAYER_STARTING_BALANCE = 10000000
POLICY_VERSION = "rules-v1"
HOLD_SECONDS = 300
LEASE_SECONDS = 90
ORCHESTRATION_POLICY = "llm-orchestration-v1"
# Invented context for the simulator. A real deployment would need a bank or device-intelligence provider.
CONTEXT_SCENARIOS = {
    "usual": {"device": {"recognised": True, "first_seen_days_ago": 400},
              "recipient_account": {"age_days": 900, "scam_reports_90d": 0}},
    "new_device": {"device": {"recognised": False, "first_seen_days_ago": 0},
                   "recipient_account": {"age_days": 900, "scam_reports_90d": 0}},
    "new_account": {"device": {"recognised": True, "first_seen_days_ago": 400},
                    "recipient_account": {"age_days": 6, "scam_reports_90d": 0}},
    "woken_account": {"device": {"recognised": True, "first_seen_days_ago": 400},
                      "recipient_account": {"age_days": 1400, "scam_reports_90d": 0, "asleep_days": 150}},
    "reported_account": {"device": {"recognised": True, "first_seen_days_ago": 400},
                         "recipient_account": {"age_days": 21, "scam_reports_90d": 3}},
}
SENDER_RETRY_POLICY = "sender-confirmed-retry-v1"
SAFETY_SIGNALS = {
    "pay_to_receive": "Someone asked me to pay or approve a debit to receive money, a refund, or a reward.",
    "refund_redirect": "Someone asked me to send an unexpected credit to a different UPI ID.",
    "remote_access": "Someone asked me to share my screen or give them remote access while I pay.",
    "impersonation_pressure": "Someone claiming to be from a bank, the police, or a government agency is pressuring me to pay now.",
}
SAFETY_REPORT_SECONDS = 600
RESUME_DELAY_SECONDS = 60
INDIA_TIME = timezone(timedelta(hours=5, minutes=30))
MAX_PAYMENT_PAISE = 10000000
HISTORY_SAMPLE_SIZE = 512


def safety_reasons(evidence):
    reasons = [SAFETY_SIGNALS[signal] for signal in evidence.get("safety_signals", [])]
    if evidence.get("recent_safety_report"):
        reasons.append("The sender recently reported a scam concern about this recipient.")
    return reasons


def validate_signals(signals):
    if not isinstance(signals, list) or len(signals) > len(SAFETY_SIGNALS) or any(
            not isinstance(signal, str) or signal not in SAFETY_SIGNALS for signal in signals):
        raise PaymentError("Choose a valid payment safety concern.")
    return sorted(set(signals))

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    available INTEGER NOT NULL CHECK (available >= 0),
    reserved INTEGER NOT NULL DEFAULT 0 CHECK (reserved >= 0)
);
CREATE TABLE IF NOT EXISTS prior_payments (
    payer TEXT NOT NULL,
    payee TEXT NOT NULL,
    amount INTEGER NOT NULL,
    settled_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS prior_payments_sender ON prior_payments(payer, settled_at);
CREATE INDEX IF NOT EXISTS prior_payments_recipient ON prior_payments(payee, settled_at);
CREATE INDEX IF NOT EXISTS prior_payments_pair_history ON prior_payments(payer, payee, settled_at);
CREATE TABLE IF NOT EXISTS sender_balance_resets (
    id INTEGER PRIMARY KEY,
    actor TEXT NOT NULL,
    previous_available INTEGER NOT NULL CHECK (previous_available >= 0),
    available INTEGER NOT NULL CHECK (available >= 0),
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS payment_control_events (
    payer TEXT NOT NULL REFERENCES accounts(id),
    revision INTEGER NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('pause', 'resume', 'limits')),
    settings TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (payer, revision)
);
CREATE TABLE IF NOT EXISTS safety_reports (
    payer TEXT NOT NULL REFERENCES accounts(id),
    payee TEXT NOT NULL REFERENCES accounts(id),
    request_key TEXT NOT NULL,
    signals TEXT NOT NULL,
    created_at REAL NOT NULL,
    stopped INTEGER NOT NULL,
    PRIMARY KEY (payer, request_key)
);
CREATE INDEX IF NOT EXISTS reports_by_recipient ON safety_reports(payer, payee, created_at);
CREATE INDEX IF NOT EXISTS reports_by_sender ON safety_reports(payer, created_at);
CREATE TABLE IF NOT EXISTS transfers (
    id TEXT PRIMARY KEY,
    payer TEXT NOT NULL REFERENCES accounts(id),
    payee TEXT NOT NULL REFERENCES accounts(id),
    amount INTEGER NOT NULL CHECK (amount > 0),
    request_key TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('held', 'settled', 'cancelled', 'expired')),
    created_at REAL NOT NULL,
    expires_at REAL,
    resolved_at REAL,
    review_note TEXT,
    verified INTEGER CHECK (verified IN (0, 1)),
    policy_version TEXT NOT NULL,
    evidence TEXT NOT NULL,
    cancelled_by TEXT,
    UNIQUE(payer, request_key)
);
CREATE INDEX IF NOT EXISTS transfer_expiry ON transfers(status, expires_at);
CREATE INDEX IF NOT EXISTS transfer_sender ON transfers(payer, status, resolved_at);
CREATE INDEX IF NOT EXISTS transfer_sender_recent ON transfers(payer, created_at);
CREATE INDEX IF NOT EXISTS transfer_recipient ON transfers(payee, status, resolved_at);
CREATE INDEX IF NOT EXISTS transfer_pair_history ON transfers(payer, payee, status, resolved_at);
CREATE TABLE IF NOT EXISTS transfer_retries (
    original_id TEXT PRIMARY KEY REFERENCES transfers(id),
    retry_id TEXT NOT NULL UNIQUE REFERENCES transfers(id),
    confirmed_by TEXT NOT NULL,
    CHECK (original_id <> retry_id)
);
CREATE TABLE IF NOT EXISTS journal (
    transfer_id TEXT NOT NULL REFERENCES transfers(id),
    operation TEXT NOT NULL,
    line INTEGER NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    bucket TEXT NOT NULL CHECK (bucket IN ('available', 'reserved')),
    delta INTEGER NOT NULL CHECK (delta <> 0),
    PRIMARY KEY (transfer_id, operation, line)
);
CREATE TABLE IF NOT EXISTS investigations (
    transfer_id TEXT PRIMARY KEY REFERENCES transfers(id),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'complete', 'closed')),
    lease_token TEXT,
    leased_until REAL,
    report TEXT
);
CREATE INDEX IF NOT EXISTS investigation_ready ON investigations(status, leased_until);
CREATE TABLE IF NOT EXISTS investigation_steps (
    transfer_id TEXT NOT NULL REFERENCES investigations(transfer_id),
    tool TEXT NOT NULL,
    completed_at REAL NOT NULL,
    PRIMARY KEY (transfer_id, tool)
);
CREATE TABLE IF NOT EXISTS payment_runs (
    transfer_id TEXT PRIMARY KEY REFERENCES transfers(id),
    phase TEXT NOT NULL CHECK (phase IN ('screening', 'deliberating', 'completed', 'reversed')),
    considered_hold INTEGER NOT NULL DEFAULT 0 CHECK (considered_hold IN (0, 1)),
    lease_token TEXT,
    leased_until REAL,
    release_after REAL
);
CREATE INDEX IF NOT EXISTS payment_runs_ready ON payment_runs(phase, leased_until);
CREATE TABLE IF NOT EXISTS payment_turns (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    transfer_id TEXT NOT NULL REFERENCES payment_runs(transfer_id),
    stage TEXT NOT NULL,
    agent TEXT NOT NULL,
    model TEXT,
    audience TEXT NOT NULL,
    decision TEXT NOT NULL,
    summary TEXT NOT NULL,
    assessment TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    UNIQUE(transfer_id, stage, agent)
);
CREATE INDEX IF NOT EXISTS payment_turns_case ON payment_turns(transfer_id, sequence);
"""


class PaymentError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
        with self.transaction() as db:
            if "assessment" not in {row["name"] for row in db.execute("PRAGMA table_info(payment_turns)")}:
                db.execute("ALTER TABLE payment_turns ADD COLUMN assessment TEXT NOT NULL DEFAULT '{}'")
            if "cancelled_by" not in {row["name"] for row in db.execute("PRAGMA table_info(transfers)")}:
                db.execute("ALTER TABLE transfers ADD COLUMN cancelled_by TEXT")
            if "release_after" not in {row["name"] for row in db.execute("PRAGMA table_info(payment_runs)")}:
                db.execute("ALTER TABLE payment_runs ADD COLUMN release_after REAL")
            if not db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
                self.seed(db)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def transaction(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    @staticmethod
    def seed(db):
        db.executemany(
            "INSERT INTO accounts(id, name, available) VALUES (?, ?, ?)",
            [(PAYER, "Demo payer", PAYER_STARTING_BALANCE), ("canteen", "Campus Canteen", 0),
             ("new-recipient", "New recipient", 0), ("rent", "Greenview Rentals", 0)],
        )
        now = time.time()
        history = [(PAYER, "canteen", amount, now - age * 3600)
                   for age, amount in enumerate((28000, 45000, 60000, 52000), start=2)]
        history.extend((f"historical-sender-{index}", "new-recipient", 800000, now - index * 180)
                       for index in range(1, 8))
        db.executemany("INSERT INTO prior_payments VALUES (?, ?, ?, ?)", history)

    @staticmethod
    def historical_amounts(db, before, payee=None):
        # Each source can stop at the index limit before merging the two histories.
        recipient_filter = "AND payee = :payee" if payee is not None else ""
        return [row["amount"] for row in db.execute(
            f"""WITH imported AS (
                    SELECT amount, settled_at AS paid_at FROM prior_payments
                    WHERE payer = :payer AND settled_at <= :before {recipient_filter}
                    ORDER BY settled_at DESC LIMIT :limit
                ), posted AS (
                    SELECT amount, resolved_at AS paid_at FROM transfers
                    WHERE payer = :payer AND status = 'settled' AND resolved_at <= :before
                      AND policy_version <> :retry {recipient_filter}
                    ORDER BY resolved_at DESC LIMIT :limit
                )
                SELECT amount FROM (SELECT * FROM imported UNION ALL SELECT * FROM posted)
                ORDER BY paid_at DESC LIMIT :limit""",
            {"payer": PAYER, "before": before, "payee": payee, "limit": HISTORY_SAMPLE_SIZE,
             "retry": SENDER_RETRY_POLICY},
        )]

    @staticmethod
    def collect_evidence(db, payee, amount, now, *, legacy_signals=True, safety_signals=()):
        history_end = now if legacy_signals else now - 600
        history = Store.historical_amounts(db, history_end)
        recipient_amounts = Store.historical_amounts(db, history_end, payee)
        # Settled transfers enter history exactly ten minutes after settlement.
        # Use the same clock for recent credits, including delayed releases.
        recent = db.execute(
            """SELECT COUNT(*) AS payment_count, COALESCE(SUM(amount), 0) AS total_paise,
                      COALESCE(MAX(amount), 0) AS largest_paise,
                      COUNT(DISTINCT payee) AS recipient_count_distinct,
                      COUNT(CASE WHEN payee = :payee THEN 1 END) AS recipient_count,
                      COALESCE(SUM(CASE WHEN payee = :payee THEN amount END), 0) AS recipient_total_paise,
                      MIN(CASE WHEN payee = :payee THEN amount END) AS recipient_smallest_paise
               FROM (
                   SELECT payee, amount FROM transfers
                   WHERE payer = :payer AND status = 'held' AND created_at > :start AND created_at <= :now
                   UNION ALL
                   SELECT payee, amount FROM transfers
                   WHERE payer = :payer AND status = 'settled' AND resolved_at > :start AND resolved_at <= :now
               )""",
            {"payee": payee, "payer": PAYER, "start": now - 600, "now": now},
        ).fetchone()
        cutoff = now - 86400
        inbound = db.execute(
            """SELECT COUNT(DISTINCT payer) AS total,
                      COUNT(DISTINCT CASE WHEN settled_at >= ? THEN payer END) AS recent FROM (
                   SELECT payer, settled_at FROM prior_payments WHERE payee = ? AND settled_at BETWEEN ? AND ?
                   UNION ALL
                   SELECT payer, resolved_at FROM transfers WHERE payee = ? AND status = 'settled'
                       AND resolved_at BETWEEN ? AND ?
               )""", (now - 1800, payee, cutoff, now, payee, cutoff, now),
        ).fetchone()
        typical = int(median(history)) if history else None
        first_payment = not recipient_amounts
        evidence = {
            "reasons": [],
            "sender_history": {"prior_payments": len(history), "median_paise": typical,
                               "first_payment_to_recipient": first_payment,
                               "recipient_prior_payments": len(recipient_amounts),
                               "recipient_median_paise": int(median(recipient_amounts)) if recipient_amounts else None,
                               "recent_payments_10m": recent["payment_count"],
                               "recent_distinct_recipients_10m": recent["recipient_count_distinct"],
                               "recent_amount_paise_10m": recent["total_paise"],
                               "largest_recent_payment_paise": recent["largest_paise"],
                               "recent_payments_to_recipient_10m": recent["recipient_count"],
                               "recent_amount_to_recipient_paise_10m": recent["recipient_total_paise"],
                               "smallest_recent_payment_to_recipient_paise": recent["recipient_smallest_paise"]},
            "recipient_activity": {"window_hours": 24, "distinct_senders": inbound["total"],
                                   "distinct_senders_30m": inbound["recent"]},
            "safety_signals": list(safety_signals),
            "recent_safety_report": not safety_signals and Store.has_recent_safety_report(db, payee, now),
        }
        if legacy_signals:
            verification_reasons = []
            if amount >= 500000:
                if first_payment:
                    verification_reasons.append("First payment of ₹5,000 or more to this recipient")
                if typical and amount >= typical * 5:
                    verification_reasons.append("Amount is at least five times the sender's typical payment")
            evidence["verification_reasons"] = verification_reasons
            evidence["reasons"].extend(verification_reasons)
            if inbound["total"] >= 5:
                evidence["reasons"].append("Recipient received payments from several distinct senders in 24 hours")
        return evidence

    @staticmethod
    def has_recent_safety_report(db, payee, now):
        return db.execute(
            """SELECT 1 FROM safety_reports WHERE payer = ?1 AND payee = ?2 AND created_at BETWEEN ?3 AND ?4
               UNION ALL
               SELECT 1 FROM transfers WHERE payer = ?1 AND payee = ?2 AND created_at BETWEEN ?3 AND ?4
               AND json_array_length(evidence, '$.safety_signals') > 0 LIMIT 1""",
            (PAYER, payee, now - SAFETY_REPORT_SECONDS, now),
        ).fetchone() is not None

    @staticmethod
    def post(db, transfer_id, operation, source, target, amount):
        for line, ((account, bucket), delta) in enumerate(((source, -amount), (target, amount))):
            db.execute(
                """UPDATE accounts SET
                       available = available + CASE WHEN ? = 'available' THEN ? ELSE 0 END,
                       reserved = reserved + CASE WHEN ? = 'reserved' THEN ? ELSE 0 END
                   WHERE id = ?""",
                (bucket, delta, bucket, delta, account),
            )
            db.execute("INSERT INTO journal VALUES (?, ?, ?, ?, ?, ?)",
                       (transfer_id, operation, line, account, bucket, delta))

    @staticmethod
    def serialize(row):
        item = dict(row)
        evidence = json.loads(item.pop("evidence"))
        item["reasons"] = evidence["reasons"]
        item["safety_review"] = safety_reasons(evidence)
        item["return_reason"] = "safety" if item["safety_review"] and item["status"] == "cancelled" else evidence.get("return_reason")
        item["hold_reasons"] = evidence.get("hold_reasons", [])
        item["risk"] = evidence.get("risk")
        item["facts"] = evidence.get("facts", [])
        item["cooling_off"] = bool(evidence.get("cooling_off"))
        item.pop("request_key")
        item["report"] = json.loads(item["report"]) if item["report"] else None
        if item.get("phase") == "screening" and item["status"] == "held":
            item["status"] = "screening"
        if item.get("phase"):
            item["considered_hold"] = bool(item["considered_hold"])
        return item

    @staticmethod
    def read_controls(db):
        row = db.execute(
            """SELECT revision, actor, action, settings, created_at FROM payment_control_events
               WHERE payer = ? ORDER BY revision DESC LIMIT 1""", (PAYER,),
        ).fetchone()
        if not row:
            return 0, {"paused": False, "resume_at": None, "limits": {
                "per_payment": None, "daily": None, "recipients": {},
            }}, None
        return row["revision"], json.loads(row["settings"]), {
            "actor": row["actor"], "action": row["action"], "created_at": row["created_at"],
        }

    @staticmethod
    def debits_paused(settings, now):
        return settings["paused"] and (settings["resume_at"] is None or settings["resume_at"] > now)

    def controls(self):
        with self.connection() as db:
            revision, settings, last_change = self.read_controls(db)
            now = time.time()
            stops = {r["payee"]: r["since"] + SAFETY_REPORT_SECONDS for r in db.execute(
                """SELECT payee, MAX(created_at) AS since FROM (
                       SELECT payee, created_at FROM safety_reports
                       WHERE payer = ?1 AND created_at BETWEEN ?2 AND ?3
                       UNION ALL
                       SELECT payee, created_at FROM transfers
                       WHERE payer = ?1 AND created_at BETWEEN ?2 AND ?3
                         AND json_array_length(evidence, '$.safety_signals') > 0
                   ) GROUP BY payee""", (PAYER, now - SAFETY_REPORT_SECONDS, now))}
        return {**settings, "paused": self.debits_paused(settings, time.time()), "revision": revision,
                "safety_stops": stops, "safety_seconds": SAFETY_REPORT_SECONDS,
                "resume_delay_seconds": RESUME_DELAY_SECONDS, "last_change": last_change}

    def change_controls(self, action, actor, *, expected_revision=None, limits=None):
        if action not in ("pause", "resume", "limits"):
            raise PaymentError("Choose a payment control.")
        with self.transaction() as db:
            revision, settings, _ = self.read_controls(db)
            now = time.time()
            if action != "pause" and (type(expected_revision) is not int or expected_revision != revision):
                raise PaymentError("Payment controls changed. Reopen the settings and try again.", 409)
            if action == "pause":
                updated = {**settings, "paused": True, "resume_at": None}
            elif action == "resume":
                if not self.debits_paused(settings, now) or settings["resume_at"] is not None:
                    return
                updated = {**settings, "resume_at": now + RESUME_DELAY_SECONDS}
            else:
                updated = {**settings, "limits": self.validate_limits(db, limits)}
            if settings != updated:
                db.execute(
                    """INSERT INTO payment_control_events(payer, revision, actor, action, settings, created_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (PAYER, revision + 1, actor, action, json.dumps(updated), now),
                )

    @staticmethod
    def validate_limits(db, limits):
        if (not isinstance(limits, dict) or set(limits) != {"per_payment", "daily", "recipients"}
                or not isinstance(limits["recipients"], dict)):
            raise PaymentError("Provide payment, daily, and recipient limits.")
        recipients = limits["recipients"]
        known = {row[0] for row in db.execute("SELECT id FROM accounts WHERE id != ?", (PAYER,))}
        if not recipients.keys() <= known:
            raise PaymentError("A recipient limit refers to an unknown account.")
        if any(value is not None and (type(value) is not int or not 1 <= value <= MAX_PAYMENT_PAISE)
               for value in (limits["per_payment"], limits["daily"], *recipients.values())):
            raise PaymentError("Limits must be between ₹0.01 and ₹100,000, or left blank.")
        return {**limits, "recipients": {key: value for key, value in recipients.items() if value is not None}}

    def check_debit_controls(self, db, payee, amount, now):
        _, settings, _ = self.read_controls(db)
        if self.debits_paused(settings, now):
            raise PaymentError("The Stop Switch is on. New outgoing payments are paused.", 409)
        limits = settings["limits"]
        if limits["per_payment"] is not None and amount > limits["per_payment"]:
            raise PaymentError("This amount exceeds your per-payment limit.", 409)
        daily, recipient_daily = limits["daily"], limits["recipients"].get(payee)
        if daily is None and recipient_daily is None:
            return
        start_of_day = datetime.fromtimestamp(now, INDIA_TIME).replace(hour=0, minute=0, second=0, microsecond=0)
        total, to_recipient = db.execute(
            """SELECT COALESCE(SUM(amount), 0), COALESCE(SUM(CASE WHEN payee = ? THEN amount END), 0)
               FROM transfers WHERE payer = ? AND
               (status = 'held' OR (status = 'settled' AND resolved_at >= ?))""",
            (payee, PAYER, start_of_day.timestamp()),
        ).fetchone()
        if daily is not None and total + amount > daily:
            raise PaymentError("This payment would exceed your daily outgoing limit.", 409)
        if recipient_daily is not None and to_recipient + amount > recipient_daily:
            raise PaymentError("This payment would exceed your daily limit for this recipient.", 409)

    def transfer(self, payee, amount, request_key, *, safety_signals=None, scenario="usual", scan=None,
                 answers=None, device_confirmed=False):
        if not isinstance(scenario, str) or scenario not in CONTEXT_SCENARIOS:
            raise PaymentError("Choose a listed simulated situation.")
        if not isinstance(payee, str) or payee == PAYER:
            raise PaymentError("Choose a valid recipient.")
        if type(amount) is not int or not 1 <= amount <= MAX_PAYMENT_PAISE:
            raise PaymentError("Provide a positive integer amount in paise, up to ₹100,000.")
        if not isinstance(request_key, str) or not 1 <= len(request_key.strip()) <= 100:
            raise PaymentError("A valid Idempotency-Key is required.")
        safety_signals = validate_signals([] if safety_signals is None else safety_signals)
        with self.transaction() as db:
            prior = db.execute("SELECT id, payee, amount, evidence FROM transfers WHERE payer = ? AND request_key = ?",
                               (PAYER, request_key)).fetchone()
            if prior:
                prior_signals = json.loads(prior["evidence"]).get("safety_signals", [])
                prior_scenario = json.loads(prior["evidence"]).get("scenario", "usual")
                if (prior["payee"], prior["amount"], prior_signals, prior_scenario) != (payee, amount, safety_signals, scenario):
                    raise PaymentError("This request key already belongs to a different payment.", 409)
                return prior["id"], False
            if scan is not None and not getattr(self, "autonomous", False):
                raise PaymentError("QR payments require the automated workspace.", 409)
            if not db.execute("SELECT 1 FROM accounts WHERE id = ?", (payee,)).fetchone():
                raise PaymentError("Recipient does not exist.", 404)
            if db.execute("SELECT available FROM accounts WHERE id = ?", (PAYER,)).fetchone()[0] < amount:
                raise PaymentError("Insufficient available demo balance.", 409)
            now = time.time()
            self.check_debit_controls(db, payee, amount, now)
            if getattr(self, "autonomous", False):
                return self.queue_transfer(db, payee, amount, request_key, now, safety_signals=safety_signals,
                                           scenario=scenario, scan=scan, answers=answers,
                                           device_confirmed=device_confirmed), True
            if safety_signals or self.has_recent_safety_report(db, payee, now):
                raise PaymentError("Stop and verify this payment request with the organisation independently.", 409)
            evidence = self.collect_evidence(db, payee, amount, now)
            held = bool(evidence["reasons"])
            transfer_id = uuid4().hex
            db.execute(
                """INSERT INTO transfers(id, payer, payee, amount, request_key, status, created_at,
                                         expires_at, resolved_at, policy_version, evidence)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (transfer_id, PAYER, payee, amount, request_key, "held" if held else "settled",
                 now, now + HOLD_SECONDS if held else None, None if held else now,
                 POLICY_VERSION, json.dumps(evidence)),
            )
            if held:
                self.post(db, transfer_id, "reserve", (PAYER, "available"), (PAYER, "reserved"), amount)
                db.execute("INSERT INTO investigations(transfer_id, status) VALUES (?, 'pending')",
                           (transfer_id,))
            else:
                self.post(db, transfer_id, "settle", (PAYER, "available"), (payee, "available"), amount)
            return transfer_id, True

    def finish(self, db, row, status, now, note, verified=False):
        transfer_id = row["id"]
        target = row["payee"] if status == "settled" else row["payer"]
        self.post(db, transfer_id, status, (row["payer"], "reserved"), (target, "available"), row["amount"])
        db.execute(
            "UPDATE transfers SET status = ?, resolved_at = ?, review_note = ?, verified = ? WHERE id = ?",
            (status, now, note, verified, transfer_id),
        )
        db.execute(
            """UPDATE investigations SET status = 'closed', lease_token = NULL, leased_until = NULL
               WHERE transfer_id = ? AND status IN ('pending', 'running')""", (transfer_id,),
        )

    def resolve(self, transfer_id, action, note, verified):
        if action not in ("release", "cancel"):
            raise PaymentError("Choose release or cancel.")
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= 600:
            raise PaymentError("Enter a review reason between 1 and 600 characters.")
        if type(verified) is not bool or (action == "release" and not verified):
            raise PaymentError("Confirm simulated verification before releasing the payment.")
        with self.transaction() as db:
            row = db.execute("SELECT * FROM transfers WHERE id = ?", (transfer_id,)).fetchone()
            if row is None:
                raise PaymentError("Transfer not found.", 404)
            if row["status"] != "held":
                raise PaymentError(f'This payment is already {row["status"]}.', 409)
            now = time.time()
            expired = row["expires_at"] <= now
            if expired:
                self.finish(db, row, "expired", now, "Verification window expired.")
            else:
                self.finish(db, row, "settled" if action == "release" else "cancelled",
                            now, note.strip(), verified if action == "release" else False)
        if expired:
            raise PaymentError("The verification window expired. The reservation was released.", 409)

    def expire(self):
        with self.transaction() as db:
            now = time.time()
            rows = db.execute(
                "SELECT * FROM transfers WHERE status = 'held' AND expires_at <= ? LIMIT 50", (now,),
            ).fetchall()
            for row in rows:
                self.finish(db, row, "expired", now, "Verification window expired.")

    def claim(self, transfer_id=None):
        with self.transaction() as db:
            now = time.time()
            row = db.execute(
                """SELECT t.id, t.amount, t.evidence FROM investigations AS j
                   JOIN transfers AS t ON t.id = j.transfer_id
                   WHERE (j.status = 'pending' OR (j.status = 'running' AND j.leased_until <= ?))
                       AND t.status = 'held' AND t.expires_at > ?
                       AND (? IS NULL OR t.id = ?)
                   ORDER BY t.created_at LIMIT 1""", (now, now, transfer_id, transfer_id),
            ).fetchone()
            if not row:
                return None
            token = uuid4().hex
            db.execute(
                """UPDATE investigations SET status = 'running', lease_token = ?, leased_until = ?
                   WHERE transfer_id = ?""", (token, now + LEASE_SECONDS, row["id"]),
            )
            db.execute("DELETE FROM investigation_steps WHERE transfer_id = ?", (row["id"],))
            return row["id"], token, row["amount"], json.loads(row["evidence"])

    def investigation_case(self, transfer_id, *, include_journal=False, include_turns=False):
        with self.connection() as db:
            db.execute("BEGIN")
            row = db.execute(
                """SELECT t.id, t.amount, t.status, t.policy_version, t.cancelled_by, a.name AS recipient, t.evidence, j.report,
                          j.status AS investigation_status, t.request_key, t.review_note,
                          r.phase, r.considered_hold, r.release_after, t.created_at, t.resolved_at, t.expires_at,
                          source.original_id AS retry_of, followup.retry_id, source.confirmed_by
                   FROM transfers AS t JOIN accounts AS a ON a.id = t.payee
                   LEFT JOIN investigations AS j ON j.transfer_id = t.id
                   LEFT JOIN payment_runs AS r ON r.transfer_id = t.id
                   LEFT JOIN transfer_retries AS source ON source.retry_id = t.id
                   LEFT JOIN transfer_retries AS followup ON followup.original_id = t.id
                   WHERE t.id = ?""", (transfer_id,),
            ).fetchone()
            if row is None:
                return None
            case = self.serialize(row)
            evidence = json.loads(row["evidence"])
            for name in ("sender_history", "recipient_activity", "verification_reasons", "context", "sender_check"):
                case[name] = evidence.get(name)
            if include_journal:
                case["journal"] = [dict(posting) for posting in db.execute(
                    """SELECT j.operation, CASE WHEN j.account_id = t.payer THEN 'sender' ELSE 'receiver' END AS party,
                              j.bucket, j.delta AS delta_paise
                       FROM journal AS j JOIN transfers AS t ON t.id = j.transfer_id
                       WHERE j.transfer_id = ? ORDER BY j.rowid""", (transfer_id,),
                )]
                case["net_postings_paise"] = sum(line["delta_paise"] for line in case["journal"])
            if include_turns:
                case["turns"] = [dict(turn) for turn in db.execute(
                    """SELECT sequence, stage, agent, model, audience, decision, summary, created_at, assessment
                       FROM payment_turns WHERE transfer_id = ? ORDER BY sequence""", (transfer_id,),
                )]
                for turn in case["turns"]:
                    turn["assessment"] = json.loads(turn["assessment"])
            return case

    def record_tool(self, transfer_id, token, tool):
        with self.transaction() as db:
            now = time.time()
            db.execute(
                """INSERT OR IGNORE INTO investigation_steps (transfer_id, tool, completed_at)
                   SELECT j.transfer_id, ?, ? FROM investigations AS j
                   JOIN transfers AS t ON t.id = j.transfer_id
                   WHERE j.transfer_id = ? AND j.status = 'running' AND j.lease_token = ?
                       AND j.leased_until > ? AND t.status = 'held' AND t.expires_at > ?""",
                (tool, now, transfer_id, token, now, now),
            )

    def review_feedback(self):
        with self.connection() as db:
            counts = db.execute(
                """SELECT COUNT(CASE WHEN status = 'settled' AND verified = 1 THEN 1 END) AS verified_releases,
                          COUNT(CASE WHEN status = 'cancelled' THEN 1 END) AS cancelled,
                          COUNT(CASE WHEN status = 'expired' THEN 1 END) AS expired
                   FROM transfers WHERE expires_at IS NOT NULL""",
            ).fetchone()
            return dict(counts)

    def shadow_summary(self, policy, limit=100):
        with self.connection() as db:
            row = db.execute(
                """WITH screen AS (
                       SELECT CASE s.decision WHEN 'reverse' THEN 'hold' ELSE s.decision END AS decision,
                              COALESCE(o.assessment, s.assessment) AS assessment
                       FROM payment_turns s LEFT JOIN payment_turns o ON o.transfer_id = s.transfer_id AND o.stage = 'opinion'
                       WHERE s.stage = 'screen' AND COALESCE(json_extract(s.assessment, '$.model_skipped'), 0) = 0
                       ORDER BY s.sequence DESC LIMIT ?
                   ), compared AS (
                       SELECT decision, CASE WHEN json_extract(assessment, '$.shadow.policy') = ?
                               THEN json_extract(assessment, '$.shadow.decision') END AS shadow FROM screen
                   )
                   SELECT COUNT(*) AS screenings, COUNT(shadow) AS scored,
                       COUNT(CASE WHEN shadow IS NOT NULL AND decision = 'hold' THEN 1 END) AS active_holds,
                       COUNT(CASE WHEN shadow = 'hold' THEN 1 END) AS shadow_holds,
                       COUNT(CASE WHEN shadow != decision THEN 1 END) AS differences
                   FROM compared""", (limit, policy),
            ).fetchone()
        return {**dict(row), "policy": policy, "window": limit}

    def complete(self, transfer_id, token, report):
        with self.transaction() as db:
            db.execute(
                """UPDATE investigations SET status = 'complete', report = ?,
                       lease_token = NULL, leased_until = NULL
                   WHERE transfer_id = ? AND status = 'running' AND lease_token = ?""",
                (json.dumps(report), transfer_id, token),
            )

    def reset_sender_balance(self, actor, expected_available):
        if type(expected_available) is not int or expected_available < 0:
            raise PaymentError("Confirm the sender balance shown in Bank operations.")
        with self.transaction() as db:
            account = db.execute("SELECT available, reserved FROM accounts WHERE id = ?", (PAYER,)).fetchone()
            if account["reserved"]:
                raise PaymentError("Wait for reserved payments to settle or reverse before resetting the balance.", 409)
            previous = account["available"]
            if previous != expected_available:
                raise PaymentError("The sender balance changed. Review the current balance and confirm again.", 409)
            if previous != PAYER_STARTING_BALANCE:
                db.execute("UPDATE accounts SET available = ? WHERE id = ?", (PAYER_STARTING_BALANCE, PAYER))
                db.execute(
                    """INSERT INTO sender_balance_resets(actor, previous_available, available, created_at)
                       VALUES (?, ?, ?, ?)""", (actor, previous, PAYER_STARTING_BALANCE, time.time()),
                )
            return {"available": PAYER_STARTING_BALANCE, "changed": previous != PAYER_STARTING_BALANCE}

    def snapshot(self, recipient=None, *, case_id=None, include_operations=True):
        with self.connection() as db:
            db.execute("BEGIN")
            accounts = db.execute("SELECT * FROM accounts ORDER BY id").fetchall()
            transfers = db.execute(
                """SELECT t.*, a.name AS recipient, j.status AS investigation_status, j.report,
                           r.phase, r.considered_hold, r.release_after, source.original_id AS retry_of, followup.retry_id
                   FROM transfers AS t JOIN accounts AS a ON a.id = t.payee
                   LEFT JOIN investigations AS j ON j.transfer_id = t.id
                   LEFT JOIN payment_runs AS r ON r.transfer_id = t.id
                   LEFT JOIN transfer_retries AS source ON source.retry_id = t.id
                   LEFT JOIN transfer_retries AS followup ON followup.original_id = t.id
                   WHERE (? IS NULL OR t.payee = ?)
                   ORDER BY (t.id = ?) DESC, (t.status = 'held') DESC, t.created_at DESC LIMIT 100""",
                (recipient, recipient, case_id),
            ).fetchall()
            journal = db.execute(
                """SELECT transfer_id, operation, account_id, bucket, delta FROM journal
                   ORDER BY rowid DESC LIMIT 100""",
            ).fetchall() if include_operations else []
            items = [self.serialize(row) for row in transfers]
            steps = {item["id"]: [] for item in items if item["investigation_status"]}
            if include_operations and steps and recipient is None:
                placeholders = ", ".join("?" for _ in steps)
                for row in db.execute(
                    f"""SELECT transfer_id, tool, completed_at FROM investigation_steps
                        WHERE transfer_id IN ({placeholders}) ORDER BY completed_at, rowid""", tuple(steps),
                ):
                    steps[row["transfer_id"]].append({"tool": row["tool"], "completed_at": row["completed_at"]})
            for item in items:
                item["investigation_steps"] = steps.get(item["id"], [])
            last_reset = db.execute(
                """SELECT actor, previous_available, available, created_at FROM sender_balance_resets
                   ORDER BY id DESC LIMIT 1""",
            ).fetchone() if include_operations and recipient is None else None
            return {
                "scenarios": SCENARIOS,
                "accounts": [dict(row) for row in accounts],
                "transfers": items,
                "journal": [dict(row) for row in journal],
                "sender_balance_reset": {"target": PAYER_STARTING_BALANCE,
                                         "last": dict(last_reset) if last_reset else None},
            }

    def view(self, role, recipient=None):
        state = self.snapshot(recipient if role == "receiver" else None, include_operations=role == "bank")
        recipients = [{"id": account["id"], "name": account["name"], "address": f'{account["id"]}@demo'}
                      for account in state["accounts"]
                      if account["id"] != PAYER]
        if role == "bank":
            return state
        details = ("id", "recipient", "payee", "amount", "status", "created_at", "resolved_at", "expires_at",
                   "phase", "considered_hold")
        if role == "sender":
            details += ("retry_of", "retry_id", "safety_review", "hold_reasons", "cancelled_by", "release_after", "return_reason", "facts", "cooling_off")
            payer = next(account for account in state["accounts"] if account["id"] == PAYER)
            return {"account": payer, "recipients": recipients,
                    "transfers": [{key: row[key] for key in details} for row in state["transfers"]]}
        account = next((row for row in state["accounts"] if row["id"] == recipient and row["id"] != PAYER), None)
        if account is None:
            raise PaymentError("Receiver profile not found.", 404)
        return {"account": {"id": account["id"], "name": account["name"], "address": f'{recipient}@demo',
                            "available": account["available"]},
                "transfers": [{key: row[key] for key in details} for row in state["transfers"]]}

    def receiver_receipt(self, transfer_id, recipient):
        with self.connection() as db:
            row = db.execute(
                """SELECT t.id, t.amount, t.resolved_at, CASE
                         WHEN t.status = 'settled' AND 1 = (
                            SELECT COUNT(*) FROM journal credit JOIN journal debit
                              ON debit.transfer_id = credit.transfer_id AND debit.operation = credit.operation
                            WHERE credit.transfer_id = t.id AND credit.line = 1 AND debit.line = 0
                              AND credit.operation IN ('settled', 'settle', 'confirmed_retry')
                              AND credit.account_id = t.payee AND credit.bucket = 'available'
                              AND debit.account_id = t.payer AND debit.bucket = CASE
                                  WHEN credit.operation = 'settled' THEN 'reserved' ELSE 'available' END
                              AND credit.delta = t.amount AND debit.delta = -t.amount
                         ) THEN 'credited'
                         WHEN t.status = 'settled' THEN 'unverified'
                         WHEN t.status = 'held' THEN 'pending'
                         ELSE 'not_credited' END AS credit_status
                   FROM transfers t WHERE t.id = ? AND t.payee = ?""", (transfer_id, recipient),
            ).fetchone()
        return dict(row) if row else None
