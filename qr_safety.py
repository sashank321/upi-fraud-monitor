"""Catch a scammer's QR code pasted over a shop's own code.

The name inside a QR is chosen by whoever printed it. Only the account behind the address identifies the payee.
"""
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
import time
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from payments import MAX_PAYMENT_PAISE, PAYER, PaymentError
from quiet_shop import HISTORY_DAYS, INDIA, india_day, quiet_shop

SCAN_SECONDS = 600
ALERT_SECONDS = 7 * 86400
PATTERN_SECONDS = 30 * 86400
KEEP_SECONDS = 90 * 86400
CHECKS_PER_MINUTE = 30
CONFIRMING_SHOPS = 2  # One shop could accuse a rival. A customer's scan never accuses anyone.
CUSTOMERS_FOR_ALARM = 3
SCREEN_CODE = "shown-on-phone"  # Marks the code on the shopkeeper's own screen, which is not the one on the counter.
ADDRESS = re.compile(r"[a-z0-9][a-z0-9._-]{1,99}@[a-z][a-z0-9.-]{1,49}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS shop_accounts (
    shop_id TEXT NOT NULL REFERENCES accounts(id), payee TEXT NOT NULL REFERENCES accounts(id),
    PRIMARY KEY (shop_id, payee));
CREATE TABLE IF NOT EXISTS qr_scans (
    id TEXT PRIMARY KEY, source TEXT NOT NULL CHECK (source IN ('payer', 'shop')), shop_id TEXT REFERENCES accounts(id),
    address TEXT NOT NULL, payee TEXT REFERENCES accounts(id), verdict TEXT NOT NULL, created_at REAL NOT NULL, transfer_id TEXT);
CREATE TABLE IF NOT EXISTS shop_days (
    shop_id TEXT NOT NULL REFERENCES accounts(id), day TEXT NOT NULL, closed_at REAL NOT NULL, PRIMARY KEY (shop_id, day));
CREATE INDEX IF NOT EXISTS qr_scans_shop ON qr_scans(shop_id, created_at);
CREATE INDEX IF NOT EXISTS qr_scans_payee ON qr_scans(payee, verdict, created_at);
"""
DEMO_SHOPS = ("canteen", "rent")


def parse_upi_qr(text):
    """Read a UPI payment QR. Reject anything a payer could mistake for one."""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000 or not text.strip().isprintable():
        raise PaymentError("This QR code could not be read. Try again in better light.")
    try:
        url = urlsplit(text.strip())
        fields = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True, max_num_fields=30) if url.query else []
    except ValueError as error:
        raise PaymentError("This QR code is damaged or is not a UPI payment code.") from error
    if url.scheme.lower() in {"http", "https"}:
        raise PaymentError("This QR code opens a website. It is not a payment code. Do not enter your PIN there.")
    if url.scheme.lower() != "upi":
        raise PaymentError("This is not a UPI payment code.")
    if url.netloc.lower() != "pay" or url.path not in {"", "/"} or url.fragment:
        raise PaymentError("This code asks for a different kind of approval, not a normal payment. Do not approve it.")
    names = [name.lower() for name, _ in fields]
    if len(names) != len(set(names)):
        raise PaymentError("This QR code contains conflicting details. Do not pay with it.")
    values = {name.lower(): value.strip() for name, value in fields}
    address = values.get("pa", "").lower()
    if not ADDRESS.fullmatch(address):
        raise PaymentError("This QR code has no valid UPI address.")
    if values.get("cu", "INR").upper() != "INR":
        raise PaymentError("This QR code does not use Indian rupees.")
    amount = None
    if values.get("am"):
        try:
            rupees = Decimal(values["am"])
            if not re.fullmatch(r"\d{1,7}(\.\d{1,2})?", values["am"]):
                raise InvalidOperation
        except InvalidOperation as error:
            raise PaymentError("This QR code has an invalid amount.") from error
        amount = int(rupees * 100)
        if not 0 <= amount <= MAX_PAYMENT_PAISE:
            raise PaymentError("The amount in this QR code is above the payment limit.")
        amount = amount or None
    return {"address": address, "claimed_name": values.get("pn", "")[:100], "amount": amount, "on_screen": values.get("tn") == SCREEN_CODE}


def plain(name):
    return re.sub(r"\W+", "", name, flags=re.UNICODE).casefold()


def install(db):
    for statement in SCHEMA.split(";"):
        if statement.strip():
            db.execute(statement)
    columns = {row["name"] for row in db.execute("PRAGMA table_info(qr_scans)")}
    if "scanner" not in columns:
        db.execute("ALTER TABLE qr_scans ADD COLUMN scanner TEXT")
    if "cleared_at" not in columns:
        db.execute("ALTER TABLE qr_scans ADD COLUMN cleared_at REAL")
    if not db.execute("SELECT 1 FROM shop_accounts LIMIT 1").fetchone():
        db.executemany("INSERT INTO shop_accounts SELECT id, id FROM accounts WHERE id = ?", [(shop,) for shop in DEMO_SHOPS])


def swap_shops(db, payee, now):
    """Count shops whose own check found this account's code in place of theirs."""
    return db.execute("""SELECT COUNT(DISTINCT shop_id) FROM qr_scans
                         WHERE payee = ? AND source = 'shop' AND verdict = 'mismatch' AND created_at > ?""",
                      (payee, now - PATTERN_SECONDS)).fetchone()[0]


def belongs(db, shop, payee):
    return bool(payee) and db.execute("SELECT 1 FROM shop_accounts WHERE shop_id = ? AND payee = ?",
                                      (shop, payee)).fetchone() is not None


def check(store, text, *, source, scanner, shop=None):
    if not getattr(store, "autonomous", False):
        raise PaymentError("QR checks require the automated workspace.", 409)
    code = parse_upi_qr(text)
    with store.transaction() as db:
        now = time.time()
        if shop is not None and (not isinstance(shop, str) or not db.execute(
                "SELECT 1 FROM shop_accounts WHERE shop_id = ?", (shop,)).fetchone()):
            raise PaymentError("Choose a listed shop.")
        recent = db.execute("SELECT COUNT(*) FROM qr_scans WHERE scanner = ? AND created_at > ?", (scanner, now - 60)).fetchone()[0]
        if recent >= CHECKS_PER_MINUTE:
            raise PaymentError("Too many QR checks. Wait a minute and try again.", 429)
        if source == "shop" and code["on_screen"]:
            raise PaymentError("That is the code on this phone. Scan the code on your counter.")
        account = None
        if code["address"].endswith("@demo"):
            account = db.execute("SELECT id, name FROM accounts WHERE id = ? AND id != ?",
                                 (code["address"].removesuffix("@demo"), PAYER)).fetchone()
        payee = account["id"] if account else None
        if shop is not None:
            verdict = "match" if belongs(db, shop, payee) else "mismatch"
        elif payee is None:
            verdict = "unknown"
        else:
            verdict = "suspicious" if swap_shops(db, payee, now) >= CONFIRMING_SHOPS else "unverified"
        scan = uuid4().hex
        db.execute("DELETE FROM qr_scans WHERE created_at < ?", (now - KEEP_SECONDS,))
        db.execute("INSERT INTO qr_scans(id, source, scanner, shop_id, address, payee, verdict, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (scan, source, scanner, shop, code["address"], payee, verdict, now))
        owner = db.execute("SELECT id, name FROM accounts WHERE id = ?", (shop,)).fetchone() if shop else None
    return {"scan": scan, "verdict": verdict, "amount": code["amount"], "address": code["address"],
            "payee": dict(account) if account else None, "shop": dict(owner) if owner else None,
            "claimed_name": code["claimed_name"],
            "name_differs": bool(account and code["claimed_name"] and plain(code["claimed_name"]) != plain(account["name"]))}


def use_scan(db, scan, payee, now):
    """Bind a payment to its scan. The server decides again, so a changed screen cannot skip the check."""
    row = db.execute("SELECT * FROM qr_scans WHERE id = ? AND source = 'payer'", (scan,)).fetchone() if isinstance(scan, str) else None
    if row is None or row["created_at"] <= now - SCAN_SECONDS or row["transfer_id"]:
        raise PaymentError("This scan has expired. Scan the QR code again.", 409)
    if row["payee"] is None or row["payee"] != payee:
        raise PaymentError("The recipient does not match the scanned QR code. Scan it again.", 409)
    if row["shop_id"] and not belongs(db, row["shop_id"], payee):
        shop = db.execute("SELECT name FROM accounts WHERE id = ?", (row["shop_id"],)).fetchone()["name"]
        raise PaymentError(f"This QR code does not belong to {shop}. No money was sent.", 409)
    return {"verdict": "match" if row["shop_id"] else row["verdict"], "shop": row["shop_id"]}


def confirm_counter(store, shop, scan):
    """Close alerts only after a genuine scan and the shopkeeper's word that every code on the counter was checked."""
    with store.transaction() as db:
        now = time.time()
        changed = db.execute("""UPDATE qr_scans SET cleared_at = ? WHERE id = ? AND shop_id = ? AND source = 'shop'
                                AND verdict = 'match' AND cleared_at IS NULL AND created_at > ?""",
                             (now, scan if isinstance(scan, str) else "", shop, now - SCAN_SECONDS)).rowcount
        if not changed:
            raise PaymentError("Scan the code on your counter again.", 409)


def close_today(store, shop):
    with store.transaction() as db:
        now = time.time()
        if not db.execute("SELECT 1 FROM shop_accounts WHERE shop_id = ?", (shop,)).fetchone():
            raise PaymentError("This account has no shop.", 404)
        db.execute("INSERT OR IGNORE INTO shop_days VALUES (?, ?, ?)", (shop, india_day(now), now))


def shop_status(store, shop):
    """What a shopkeeper needs: a genuine code, warnings about other codes, and whether payments went quiet."""
    if not getattr(store, "autonomous", False):
        return None
    with store.connection() as db:
        now = time.time()
        owner = db.execute("""SELECT id, name FROM accounts WHERE id = ?
                              AND EXISTS (SELECT 1 FROM shop_accounts WHERE shop_id = accounts.id)""", (shop,)).fetchone()
        if owner is None:
            return None
        cleared = db.execute("SELECT MAX(cleared_at) FROM qr_scans WHERE shop_id = ?", (shop,)).fetchone()[0] or 0
        rows = db.execute("""SELECT COALESCE(a.name, s.address) AS name, MAX(s.source = 'shop') AS confirmed,
                                    COUNT(DISTINCT CASE WHEN s.source = 'payer' THEN s.scanner END) AS customers, MAX(s.created_at) AS last
                             FROM qr_scans s LEFT JOIN accounts a ON a.id = s.payee
                             WHERE s.shop_id = ? AND s.verdict = 'mismatch' AND s.created_at > ?
                             GROUP BY s.address ORDER BY confirmed DESC, customers DESC, last DESC LIMIT 5""",
                          (shop, max(cleared, now - ALERT_SECONDS))).fetchall()
        midnight = datetime.fromtimestamp(now, INDIA).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        today = db.execute("""SELECT COUNT(*) AS payments, COALESCE(SUM(amount), 0) AS amount, MAX(resolved_at) AS last FROM transfers
                              WHERE status = 'settled' AND resolved_at >= ? AND payee IN (SELECT payee FROM shop_accounts WHERE shop_id = ?)""",
                           (midnight, shop)).fetchone()
        closed = db.execute("SELECT 1 FROM shop_days WHERE shop_id = ? AND day = ?", (shop, india_day(now))).fetchone()
        credits = [row[0] for row in db.execute("""
            SELECT p.settled_at FROM prior_payments p JOIN shop_accounts s ON s.payee = p.payee WHERE s.shop_id = ?1 AND p.settled_at BETWEEN ?2 AND ?3
            UNION ALL SELECT t.resolved_at FROM transfers t JOIN shop_accounts s ON s.payee = t.payee
            WHERE s.shop_id = ?1 AND t.status = 'settled' AND t.resolved_at BETWEEN ?2 AND ?3""", (shop, now - HISTORY_DAYS * 86400, now))]
    return {"address": owner["id"] + "@demo", "name": owner["name"], "last_check": cleared or None,
            "checked_today": bool(cleared) and india_day(cleared) == india_day(now), "screen_code": SCREEN_CODE,
            "alerts": [{"name": row["name"], "customers": row["customers"],
                        "urgent": bool(row["confirmed"]) or row["customers"] >= CUSTOMERS_FOR_ALARM} for row in rows],
            "today": dict(today), "closed_today": bool(closed), "quiet": None if closed else quiet_shop(credits, now)}


def shops(store):
    if not getattr(store, "autonomous", False):
        return []
    with store.connection() as db:
        return [dict(row) for row in db.execute("""SELECT id, name FROM accounts
            WHERE id IN (SELECT shop_id FROM shop_accounts) ORDER BY name""")]
