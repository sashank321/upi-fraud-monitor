"""A daily shop sign, and payment alerts on a helper's phone.

Both follow Adewusi et al., "Security and Privacy Considerations for Confirming Payments in Rwandan Mobile Money Systems"
(USENIX Security 2026). See docs/UPI-FRAUD-RESEARCH.md.
"""
from hashlib import sha256
from hmac import digest
import secrets
import time

from payments import PAYER, PaymentError
import qr_safety
from quiet_shop import india_day

# Common things with clearly different shapes, so nobody has to read. The browser holds each picture and its name.
PICTURES = ("elephant", "cow", "monkey", "fish", "hen", "moon", "sun", "star", "tree", "rose", "banana", "apple", "grapes", "chilli",
            "bicycle", "bus", "tractor", "ball", "key", "umbrella", "bell", "house", "book", "glasses")
INVITE_SECONDS = 600
HELPER_SECONDS = 30 * 86400
MAX_HELPERS = 5
WRONG_CODES_PER_MINUTE = 10
RECENT_PAYMENTS = 20
SCHEMA = """
CREATE TABLE IF NOT EXISTS sign_secret (id INTEGER PRIMARY KEY CHECK (id = 1), secret BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS shop_invites (
    shop_id TEXT PRIMARY KEY REFERENCES accounts(id), digest TEXT NOT NULL UNIQUE, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS shop_helpers (
    id TEXT PRIMARY KEY, shop_id TEXT NOT NULL REFERENCES accounts(id), name TEXT NOT NULL,
    digest TEXT NOT NULL UNIQUE, created_at REAL NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS wrong_invites (at REAL NOT NULL);
"""


def install(db):
    for statement in SCHEMA.split(";"):
        if statement.strip():
            db.execute(statement)
    db.execute("INSERT OR IGNORE INTO sign_secret VALUES (1, ?)", (secrets.token_bytes(32),))


def hashed(value):
    return sha256(value.encode()).hexdigest()


def sign(db, account, when):
    """The same picture and number all day for one shop. Nobody has to choose or remember it."""
    secret = db.execute("SELECT secret FROM sign_secret").fetchone()[0]
    owner = db.execute("SELECT shop_id FROM shop_accounts WHERE payee = ? ORDER BY shop_id LIMIT 1", (account,)).fetchone()
    value = digest(secret, f"{owner['shop_id'] if owner else account}|{india_day(when)}".encode(), "sha256")
    return {"picture": PICTURES[int.from_bytes(value[:4], "big") % len(PICTURES)], "number": 10 + int.from_bytes(value[4:8], "big") % 90}


def add_payer_details(store, view):
    """A payer sees a shop's sign only on money that reached that account today, never before paying."""
    if not getattr(store, "autonomous", False):
        return view
    with store.connection() as db:
        now = time.time()
        for payment in view["transfers"]:
            fresh = payment["status"] == "settled" and payment["resolved_at"] and india_day(payment["resolved_at"]) == india_day(now)
            payment["sign"] = sign(db, payment["payee"], now) if fresh else None
        paid = {row[0] for row in db.execute(
            "SELECT payee FROM prior_payments WHERE payer = ? UNION SELECT payee FROM transfers WHERE payer = ? AND status = 'settled'", (PAYER, PAYER))}
        for account in view["recipients"]:
            # Only warnings. A "trusted" mark would sit on many account-takeover payments, which go to familiar people.
            account["warning"] = ("reported" if qr_safety.swap_shops(db, account["id"], now) >= qr_safety.CONFIRMING_SHOPS
                                  else None if account["id"] in paid else "new")
    return view


def shop_details(store, shop):
    """What only the owner sees."""
    with store.connection() as db:
        now = time.time()
        return {"sign": sign(db, shop, now), "helpers": [dict(row) for row in db.execute(
            "SELECT id, name, created_at FROM shop_helpers WHERE shop_id = ? AND expires_at > ? ORDER BY created_at", (shop, now))]}


def invite(store, shop):
    with store.transaction() as db:
        now = time.time()
        if not db.execute("SELECT 1 FROM shop_accounts WHERE shop_id = ?", (shop,)).fetchone():
            raise PaymentError("This account has no shop.", 404)
        db.execute("DELETE FROM shop_helpers WHERE expires_at <= ?", (now,))
        db.execute("DELETE FROM shop_invites WHERE expires_at <= ? OR shop_id = ?", (now, shop))
        if db.execute("SELECT COUNT(*) FROM shop_helpers WHERE shop_id = ?", (shop,)).fetchone()[0] >= MAX_HELPERS:
            raise PaymentError(f"You can add {MAX_HELPERS} helpers. Remove one first.", 409)
        while True:
            code = f"{secrets.randbelow(10**6):06}"
            if not db.execute("SELECT 1 FROM shop_invites WHERE digest = ?", (hashed(code),)).fetchone():
                break
        db.execute("INSERT INTO shop_invites VALUES (?, ?, ?)", (shop, hashed(code), now + INVITE_SECONDS))
    return {"code": code, "expires_at": now + INVITE_SECONDS}


def join(store, code, name):
    """Exchange a code for a phone that can see payments arrive and nothing else."""
    if not getattr(store, "autonomous", False):
        raise PaymentError("Helper phones require the automated workspace.", 409)
    name = " ".join(name.split()) if isinstance(name, str) else ""
    if not 1 <= len(name) <= 30 or not name.isprintable():
        raise PaymentError("Enter your name, up to 30 letters.")
    code = "".join(code.split()) if isinstance(code, str) else ""
    token, joined = secrets.token_urlsafe(32), False
    with store.transaction() as db:
        now = time.time()
        db.execute("DELETE FROM wrong_invites WHERE at <= ?", (now - 60,))
        if db.execute("SELECT COUNT(*) FROM wrong_invites").fetchone()[0] >= WRONG_CODES_PER_MINUTE:
            raise PaymentError("Too many wrong codes. Wait a minute and try again.", 429)
        row = db.execute("SELECT shop_id FROM shop_invites WHERE digest = ? AND expires_at > ?", (hashed(code), now)).fetchone()
        if row:
            db.execute("DELETE FROM shop_invites WHERE shop_id = ?", (row["shop_id"],))
            db.execute("INSERT INTO shop_helpers VALUES (?, ?, ?, ?, ?, ?)",
                       (secrets.token_hex(8), row["shop_id"], name, hashed(token), now, now + HELPER_SECONDS))
            joined = True
        else:
            db.execute("INSERT INTO wrong_invites VALUES (?)", (now,))
    if not joined:  # Raised after the count is saved.
        raise PaymentError("This code is wrong or has expired. Ask the shop owner for a new one.", 401)
    return token


def helper(store, token):
    if not token or not getattr(store, "autonomous", False):
        return None
    with store.connection() as db:
        row = db.execute("SELECT id, shop_id, name FROM shop_helpers WHERE digest = ? AND expires_at > ?", (hashed(token), time.time())).fetchone()
    return dict(row) if row else None


def remove(store, shop, identity):
    with store.transaction() as db:
        if not db.execute("DELETE FROM shop_helpers WHERE id = ? AND shop_id = ?", (identity if isinstance(identity, str) else "", shop)).rowcount:
            raise PaymentError("This helper was already removed.", 404)


def helper_view(store, person):
    """No balance, no daily total and no payer names. A helper needs only to know that money arrived."""
    status = qr_safety.shop_status(store, person["shop_id"])
    with store.connection() as db:
        now = time.time()
        payments = [dict(row) for row in db.execute("""SELECT id, amount, resolved_at, status FROM transfers WHERE status = 'settled' AND resolved_at > ?
            AND payee IN (SELECT payee FROM shop_accounts WHERE shop_id = ?) ORDER BY resolved_at DESC LIMIT ?""",
                                                    (now - 86400, person["shop_id"], RECENT_PAYMENTS))]
        status["sign"] = sign(db, person["shop_id"], now)
    status["today"] = {"last": status["today"]["last"]}
    return {"joined": True, "name": person["name"], "account": {"id": person["shop_id"], "name": status["name"]},
            "shop": status, "payments": payments}
