from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from autonomous_store import AutonomousStore
from demo_auth import DemoAuth
from laya_decisions import context_concerns
from operations import ledger_status
from payments import PaymentError
import qr_safety
from qr_safety import SCREEN_CODE, check, close_today, confirm_counter, parse_upi_qr, shop_status
from quiet_shop import quiet_shop

GENUINE = "upi://pay?pa=canteen@demo&pn=Campus%20Canteen&cu=INR"
SWAPPED = "upi://pay?pa=new-recipient@demo&pn=Campus%20Canteen&cu=INR"  # The printed name is a lie.


class ParseTest(unittest.TestCase):
    def test_reads_real_variants(self):
        for text, amount in ((GENUINE, None), ("UPI://PAY?PA=Canteen@Demo&am=40.5", 4050), (GENUINE + "&am=0", None),
                             (GENUINE + "&mc=5411&tr=abc&sign=MEUCIQ==", None), (f"  {GENUINE}\n", None), (GENUINE + "&am=", None)):
            with self.subTest(text=text):
                code = parse_upi_qr(text)
                self.assertEqual((code["address"], code["amount"]), ("canteen@demo", amount))

    def test_rejects_codes_that_only_look_like_payments(self):
        for text, reason in (
            (None, "could not be read"), ("", "could not be read"), ("x" * 1001, "could not be read"), ("upi://pay?pa=a\x00b@demo", "could not be read"),
            ("https://pay.example/canteen@demo", "opens a website"), ("canteen@demo", "not a UPI"), ("javascript:alert(1)", "not a UPI"),
            ("upi://collect?pa=canteen@demo&am=5000", "Do not approve"), ("upi://mandate?pa=canteen@demo", "Do not approve"),
            (GENUINE + "&pa=new-recipient@demo", "conflicting"), (GENUINE + "&PA=new-recipient@demo", "conflicting"),
            ("upi://pay?pn=Canteen", "no valid UPI address"), ("upi://pay?pa=c\u0430nteen@demo", "no valid UPI address"),
            (GENUINE.replace("INR", "USD"), "Indian rupees"), (GENUINE + "&am=-5", "invalid amount"), (GENUINE + "&am=1e9", "invalid amount"),
            (GENUINE + "&am=NaN", "invalid amount"), (GENUINE + "&am=100000.01", "above the payment limit"), ("upi://pay?" + "a&" * 40, "damaged"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(PaymentError, reason):
                parse_upi_qr(text)


class SwapTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = AutonomousStore(Path(folder.name) / "qr.sqlite3")

    def scan(self, text, shop="canteen", source="payer", scanner=None):
        return check(self.store, text, source=source, scanner=scanner or (shop if source == "shop" else "demo-payer"), shop=shop)

    def test_swapped_code_cannot_be_paid_even_for_a_small_amount(self):
        result = self.scan(SWAPPED)
        self.assertEqual((result["verdict"], result["payee"]["name"], result["shop"]["name"], result["name_differs"]),
                         ("mismatch", "New recipient", "Campus Canteen", True))
        with self.assertRaisesRegex(PaymentError, "does not belong to Campus Canteen. No money was sent"):
            self.store.transfer("new-recipient", 4000, "swapped", scan=result["scan"])
        state = ledger_status(self.store.path)
        self.assertTrue(state["balanced"])
        self.assertEqual((self.store.view("sender")["account"]["available"], state["reserved_paise"]), (10000000, 0))

    def test_genuine_code_pays_once(self):
        result = self.scan(GENUINE)
        self.assertEqual((result["verdict"], result["name_differs"]), ("match", False))
        payment, _ = self.store.transfer("canteen", 4000, "genuine", scan=result["scan"])
        self.assertEqual(self.store.transfer("canteen", 4000, "genuine", scan=result["scan"]), (payment, False))
        with self.assertRaisesRegex(PaymentError, "expired"):
            self.store.transfer("canteen", 4000, "second", scan=result["scan"])
        self.assertEqual(self.store.receiver_receipt(payment, "canteen")["credit_status"], "credited")

    def test_scan_cannot_be_moved_to_another_recipient_or_reused_late(self):
        result = self.scan(GENUINE)
        with self.assertRaisesRegex(PaymentError, "does not match the scanned"):
            self.store.transfer("new-recipient", 4000, "moved", scan=result["scan"])
        for scan in ("missing", 5, {}, self.scan(GENUINE, source="shop")["scan"]):
            with self.subTest(scan=scan), self.assertRaisesRegex(PaymentError, "expired"):
                self.store.transfer("canteen", 4000, "bad", scan=scan)
        with patch("payments.time.time", return_value=time.time() + qr_safety.SCAN_SECONDS + 1), self.assertRaisesRegex(PaymentError, "expired"):
            self.store.transfer("canteen", 4000, "late", scan=result["scan"])

    def test_two_payments_cannot_share_one_scan(self):
        scan = self.scan(GENUINE)["scan"]

        def pay(key):
            try:
                return self.store.transfer("canteen", 4000, key, scan=scan)[1]
            except PaymentError:
                return False
        with ThreadPoolExecutor(6) as pool:
            self.assertEqual(sum(pool.map(pay, map(str, range(6)))), 1)

    def test_unlisted_shop_asks_for_confirmation_and_unknown_address_cannot_be_paid(self):
        self.assertEqual(self.scan(GENUINE, shop=None)["verdict"], "unverified")
        self.assertTrue(self.scan(SWAPPED, shop=None)["name_differs"])
        unknown = self.scan("upi://pay?pa=stranger@bank&pn=Campus%20Canteen", shop=None)
        self.assertEqual((unknown["verdict"], unknown["payee"]), ("unknown", None))
        self.assertEqual(self.scan("upi://pay?pa=stranger@bank")["verdict"], "mismatch")
        self.assertIsNone(self.scan("upi://pay?pa=demo-payer@demo", shop=None)["payee"])
        with self.assertRaisesRegex(PaymentError, "listed shop"):
            self.scan(GENUINE, shop="new-recipient")

    def test_one_customer_raises_a_gentle_notice_and_the_shop_or_many_customers_an_alarm(self):
        self.assertEqual(shop_status(self.store, "canteen")["alerts"], [])
        for _ in range(5):
            self.scan(SWAPPED)
        alert, = shop_status(self.store, "canteen")["alerts"]
        self.assertEqual(alert, {"name": "New recipient", "customers": 1, "urgent": False})
        self.assertEqual(shop_status(self.store, "rent")["alerts"], [])
        self.assertIsNone(shop_status(self.store, "new-recipient"))
        for customer in ("second", "third"):
            self.scan(SWAPPED, scanner=customer)
        self.assertTrue(shop_status(self.store, "canteen")["alerts"][0]["urgent"])
        self.scan(SWAPPED, shop="rent", source="shop")
        self.assertTrue(shop_status(self.store, "rent")["alerts"][0]["urgent"])

    def test_alert_closes_only_after_a_counter_scan_and_confirmation(self):
        self.scan(SWAPPED, source="shop")
        with self.assertRaisesRegex(PaymentError, "code on your counter"):
            self.scan(GENUINE + "&tn=" + SCREEN_CODE, source="shop")
        clean = self.scan(GENUINE, source="shop")
        self.assertEqual(len(shop_status(self.store, "canteen")["alerts"]), 1)
        wrong = self.scan(SWAPPED, source="shop")
        others = self.scan(GENUINE.replace("canteen", "rent"), shop="rent", source="shop")
        for scan in (wrong["scan"], others["scan"], self.scan(GENUINE)["scan"], "missing", None, 5):
            with self.subTest(scan=scan), self.assertRaises(PaymentError):
                confirm_counter(self.store, "canteen", scan)
        confirm_counter(self.store, "canteen", clean["scan"])
        status = shop_status(self.store, "canteen")
        self.assertEqual((status["alerts"], status["checked_today"]), ([], True))
        with self.assertRaises(PaymentError):
            confirm_counter(self.store, "canteen", clean["scan"])
        self.scan(SWAPPED)
        self.assertEqual(len(shop_status(self.store, "canteen")["alerts"]), 1)
        # Customers can still pay from the code on the shopkeeper's screen.
        self.assertEqual(self.scan(GENUINE + "&tn=" + SCREEN_CODE)["verdict"], "match")

    def concern(self, payee="new-recipient"):
        payment, _ = self.store.transfer(payee, 4000, str(time.time_ns()))
        return context_concerns(self.store.dialogue(payment))

    def test_customers_cannot_frame_an_account(self):
        for customer in map(str, range(10)):
            for shop in ("canteen", "rent"):
                self.scan(SWAPPED, shop=shop, scanner=customer)
        self.assertEqual(self.scan(SWAPPED, shop=None)["verdict"], "unverified")
        self.assertEqual(self.concern(), [])

    def test_one_shop_cannot_accuse_an_account_but_two_can(self):
        for _ in range(5):
            self.scan(SWAPPED, source="shop")
        self.assertEqual((self.scan(SWAPPED, shop=None)["verdict"], self.concern()), ("unverified", []))
        self.scan(SWAPPED, shop="rent", source="shop")
        self.assertEqual(self.scan(SWAPPED, shop=None)["verdict"], "suspicious")
        self.assertEqual(self.concern(), ["Several shops found this account's QR code in place of their own"])
        self.assertEqual(self.concern("canteen"), [])  # The shared scenario table must not keep another case's reports.

    def test_rate_limit_applies_to_each_person(self):
        for _ in range(qr_safety.CHECKS_PER_MINUTE):
            self.scan(GENUINE.replace("canteen", "rent"), shop="rent", source="shop")
        with self.assertRaises(PaymentError) as limited:
            self.scan(GENUINE, shop="rent", source="shop")
        self.assertEqual(limited.exception.status, 429)
        self.assertEqual(self.scan(GENUINE, source="shop")["verdict"], "match")
        self.assertEqual(self.scan(GENUINE)["verdict"], "match")

    def test_older_database_is_upgraded_without_losing_scans(self):
        with self.store.transaction() as db:
            db.execute("DROP TABLE qr_scans")
            db.execute("""CREATE TABLE qr_scans (id TEXT PRIMARY KEY, source TEXT NOT NULL, shop_id TEXT, address TEXT NOT NULL,
                          payee TEXT, verdict TEXT NOT NULL, created_at REAL NOT NULL, transfer_id TEXT)""")
            db.execute("INSERT INTO qr_scans VALUES ('old', 'payer', 'canteen', 'x@demo', NULL, 'mismatch', ?, NULL)", (time.time(),))
        self.store = AutonomousStore(self.store.path)
        self.assertEqual(shop_status(self.store, "canteen")["alerts"][0]["name"], "x@demo")
        self.assertEqual(self.scan(GENUINE)["verdict"], "match")

    def test_quiet_warning_reaches_the_shop_and_a_closed_day_silences_it(self):
        now = 1_790_000_000 // 86400 * 86400 + 12 * 3600
        with self.store.transaction() as db:
            db.execute("DELETE FROM prior_payments")
            db.executemany("INSERT INTO prior_payments VALUES (?, 'canteen', 2000, ?)",
                           [(f"c{day}-{n}", now - day * 86400 - n * 600) for day in range(1, 25) for n in range(18)])
        with patch("qr_safety.time.time", return_value=now):
            self.assertEqual(shop_status(self.store, "canteen")["quiet"], {"hours": 3, "received": 0, "usual": 18})
            self.assertIsNone(shop_status(self.store, "rent")["quiet"])
            close_today(self.store, "canteen")
            close_today(self.store, "canteen")
            status = shop_status(self.store, "canteen")
            self.assertEqual((status["quiet"], status["closed_today"]), (None, True))
        with patch("qr_safety.time.time", return_value=now + 86400):
            self.assertFalse(shop_status(self.store, "canteen")["closed_today"])
        with self.assertRaises(PaymentError):
            close_today(self.store, "new-recipient")


class QuietShopTest(unittest.TestCase):
    now = 1_790_000_000 // 86400 * 86400 + 12 * 3600

    def days(self, days, count=18, skip=()):
        return [self.now - day * 86400 - n * 600 for day in days if day not in skip for n in range(count)]

    def test_stays_silent_when_it_cannot_know(self):
        for name, credits in (("new shop", self.days(range(1, 9))), ("no payments ever", []), ("tiny shop", self.days(range(1, 28), 3)),
                              ("normal day", self.days(range(0, 28))), ("slow but trading", self.days(range(1, 28)) + self.days([0], 5)),
                              ("weekly holiday", self.days(range(1, 28), skip=(7, 14, 21))),
                              ("shop that stopped long ago", self.days(range(20, 28)))):
            with self.subTest(name=name):
                self.assertIsNone(quiet_shop(credits, self.now))

    def test_warns_when_money_stops_even_with_an_unsorted_history_or_one_festival(self):
        self.assertEqual(quiet_shop(self.days(range(1, 28))[::-1], self.now)["received"], 0)
        self.assertIsNotNone(quiet_shop(self.days(range(1, 28)) + self.days([3], 18), self.now))


class SignInTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = AutonomousStore(Path(folder.name) / "auth.sqlite3")

    def test_wrong_passwords_lock_one_account_only(self):
        auth = DemoAuth(self.store, self.store.path.with_suffix(".signins.json"))
        with patch.object(auth, "hash_password", side_effect=lambda value: b"x" * 32 if value == "right" else b"y" * 32):
            auth.passwords = {name: b"x" * 32 for name in auth.passwords}
            for name in ["sender"] * 11 + ["stranger"] * 40:
                with self.assertRaises(PaymentError) as error:
                    auth.check_password(name, "wrong")
            self.assertEqual(error.exception.status, 429)
            with self.assertRaises(PaymentError) as locked:
                auth.check_password("sender", "right")
            self.assertEqual(locked.exception.status, 429)
            auth.check_password("bank", "right")


if __name__ == "__main__":
    unittest.main()
