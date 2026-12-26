from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from autonomous_store import AutonomousStore
from demo_auth import DemoAuth
from operations import ledger_status
from payments import PaymentError
import qr_safety
from qr_safety import check, parse_upi_qr, shop_status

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

    def scan(self, text, shop="canteen", source="payer"):
        return check(self.store, text, source=source, shop=shop)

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

    def test_shopkeeper_is_alerted_and_a_clean_check_closes_the_alert(self):
        self.assertEqual(shop_status(self.store, "canteen")["alerts"], [])
        self.scan(SWAPPED)
        self.scan(SWAPPED)
        alert, = shop_status(self.store, "canteen")["alerts"]
        self.assertEqual((alert["name"], alert["scans"]), ("New recipient", 2))
        self.assertEqual(shop_status(self.store, "rent")["alerts"], [])
        self.assertIsNone(shop_status(self.store, "new-recipient"))
        self.assertEqual(self.scan(GENUINE, source="shop")["verdict"], "match")
        self.assertEqual(shop_status(self.store, "canteen")["alerts"], [])
        self.scan(SWAPPED)
        self.assertEqual(len(shop_status(self.store, "canteen")["alerts"]), 1)

    def test_one_payer_scan_cannot_frame_an_account(self):
        self.scan(SWAPPED)
        self.assertEqual(self.scan(SWAPPED, shop=None)["verdict"], "unverified")
        payment, _ = self.store.transfer("new-recipient", 4000, "direct")
        self.assertNotIn("shops_reporting_swapped_qr", self.store.dialogue(payment)["context"]["recipient_account"])

    def test_confirmed_or_repeated_swaps_send_other_payments_to_review(self):
        for source, shops in (("shop", ["canteen"]), ("payer", ["canteen", "rent"])):
            with self.subTest(source=source):
                self.store = AutonomousStore(self.store.path.with_name(source + ".sqlite3"))
                for shop in shops:
                    self.scan(SWAPPED, shop=shop, source=source)
                self.assertEqual(self.scan(SWAPPED, shop=None)["verdict"], "suspicious")
                payment, _ = self.store.transfer("new-recipient", 4000, "small")
                case = self.store.dialogue(payment)
                self.assertEqual(case["status"], "screening")
                self.assertEqual(case["context"]["recipient_account"]["shops_reporting_swapped_qr"], len(shops))
                # The shared scenario table must not keep one case's reports.
                other, _ = self.store.transfer("canteen", 4000, "other")
                self.assertEqual(self.store.dialogue(other)["status"], "settled")

    def test_checks_are_rate_limited(self):
        for _ in range(qr_safety.CHECKS_PER_MINUTE):
            self.scan(GENUINE)
        with self.assertRaises(PaymentError) as limited:
            self.scan(GENUINE)
        self.assertEqual(limited.exception.status, 429)
        self.assertEqual(self.scan(GENUINE, source="shop")["verdict"], "match")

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
