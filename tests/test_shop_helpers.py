from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import patch

from app import Handler
from autonomous_store import AutonomousStore
from demo_auth import DemoAuth
from payments import PaymentError
import qr_safety
import shop_helpers

DAY = 86400
SWAPPED = "upi://pay?pa=new-recipient@demo&pn=Campus%20Canteen&cu=INR"
GENUINE = "upi://pay?pa=canteen@demo&pn=Campus%20Canteen&cu=INR"


class SignTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sign.sqlite3"
        self.store = AutonomousStore(self.path)

    def sign(self, account, when):
        with self.store.connection() as db:
            return shop_helpers.sign(db, account, when)

    def paid(self, reference):
        view = shop_helpers.add_payer_details(self.store, self.store.view("sender"))
        return next(item for item in view["transfers"] if item["id"] == reference)["sign"]

    def test_customer_sees_the_shops_sign_only_after_paying_that_shop(self):
        shop = shop_helpers.shop_details(self.store, "canteen")["sign"]
        paid, _ = self.store.transfer("canteen", 4000, "small")
        self.assertEqual(self.paid(paid), shop)
        waiting, _ = self.store.transfer("canteen", 70000, "screened")
        self.assertIsNone(self.paid(waiting))
        self.store.cancel_pending(waiting, "sender")
        self.assertIsNone(self.paid(waiting))
        view = shop_helpers.add_payer_details(self.store, self.store.view("sender"))
        self.assertNotIn("sign", json.dumps(view["recipients"]))

    def test_a_payment_to_a_swapped_code_shows_a_different_sign(self):
        signs = [self.sign(account, 1_790_000_000 + day * DAY) for day in range(200) for account in ("canteen", "new-recipient")]
        same = sum(signs[i] == signs[i + 1] for i in range(0, 400, 2))
        self.assertLessEqual(same, 2)  # One chance in 2,160 each day.

    def test_yesterdays_screenshot_does_not_match_today(self):
        start = 1_790_000_000
        signs = [self.sign("canteen", start + day * DAY) for day in range(400)]
        self.assertLessEqual(sum(a == b for a, b in zip(signs, signs[1:])), 3)
        self.assertEqual(len({item["picture"] for item in signs}), len(shop_helpers.PICTURES))
        self.assertTrue(all(10 <= item["number"] <= 99 for item in signs))
        paid, _ = self.store.transfer("canteen", 4000, "old")
        with patch("shop_helpers.time.time", return_value=time.time() + DAY):
            self.assertIsNone(self.paid(paid))

    def test_sign_stays_the_same_all_day_and_after_a_restart(self):
        midnight = 1_790_000_000 // DAY * DAY - 5.5 * 3600
        self.assertEqual(self.sign("canteen", midnight + 1), self.sign("canteen", midnight + DAY - 1))
        before = self.sign("canteen", midnight)
        self.store = AutonomousStore(self.path)
        self.assertEqual(self.sign("canteen", midnight), before)
        other = AutonomousStore(self.path.with_name("other.sqlite3"))
        with self.store.connection() as one, other.connection() as two:
            self.assertNotEqual(*[db.execute("SELECT secret FROM sign_secret").fetchone()[0] for db in (one, two)])

    def test_two_accounts_of_one_shop_share_its_sign(self):
        with self.store.transaction() as db:
            db.execute("INSERT INTO shop_accounts VALUES ('canteen', 'new-recipient')")
        self.assertEqual(self.sign("new-recipient", time.time()), self.sign("canteen", time.time()))

    def test_recipients_carry_warnings_and_never_a_trusted_mark(self):
        def marks():
            return {item["id"]: item["warning"] for item in shop_helpers.add_payer_details(self.store, self.store.view("sender"))["recipients"]}
        self.assertEqual(marks(), {"canteen": None, "rent": "new", "new-recipient": "new"})
        for shop in ("canteen", "rent"):
            qr_safety.check(self.store, SWAPPED, source="shop", scanner=shop, shop=shop)
        self.assertEqual(marks()["new-recipient"], "reported")
        self.assertLessEqual(set(marks().values()), {None, "new", "reported"})


class HelperTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = AutonomousStore(Path(folder.name) / "helper.sqlite3")
        auth = DemoAuth(self.store, Path(folder.name) / "signins.json")
        self.passwords = json.loads((Path(folder.name) / "signins.json").read_text(encoding="utf-8"))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, store=self.store, auth=auth, model=None, public_url=None, openbot_url=None))
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.owner = self.login("canteen")

    def request(self, path, body=None, cookie=""):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body),
                               {"Cookie": cookie, "Origin": f"http://127.0.0.1:{self.server.server_port}", "Content-Type": "application/json"})
            response = connection.getresponse()
            raw = response.read()
            return response.status, json.loads(raw) if raw[:1] == b"{" else raw, response.headers.get("Set-Cookie", "")
        finally:
            connection.close()

    def login(self, name):
        return self.request("/api/login", {"username": name, "password": self.passwords[name]})[2].split(";")[0]

    def join(self, name="Ravi"):
        code = self.request("/api/receiver/helper-invite", {}, self.owner)[1]["code"]
        status, _, cookie = self.request("/api/helper/join", {"code": code, "name": name})
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly; SameSite=Strict", cookie)
        return cookie.split(";")[0], code

    def test_helper_sees_payments_arrive_but_no_balance_total_or_names(self):
        helper, _ = self.join()
        self.store.transfer("canteen", 4000, "tea")
        self.store.transfer("rent", 4100, "another shop")
        status, view, _ = self.request("/api/helper", cookie=helper)
        self.assertEqual((status, [item["amount"] for item in view["payments"]]), (200, [4000]))
        self.assertEqual(set(view["payments"][0]), {"id", "amount", "resolved_at", "status"})
        self.assertEqual(view["shop"]["sign"], shop_helpers.shop_details(self.store, "canteen")["sign"])
        text = json.dumps(view)
        self.assertEqual(set(view["shop"]["today"]), {"last"})
        for word in ("available", "balance", "payer", "Demo payer", "helpers", "rent"):
            self.assertNotIn(word, text)

    def test_helper_can_check_the_counter_and_cannot_do_anything_else(self):
        helper, _ = self.join()
        self.assertEqual(self.request("/api/helper/qr-check", {"qr": SWAPPED}, helper)[1]["verdict"], "mismatch")
        self.assertTrue(self.request("/api/receiver", cookie=self.owner)[1]["shop"]["alerts"][0]["urgent"])
        good = self.request("/api/helper/qr-check", {"qr": GENUINE}, helper)[1]
        self.assertEqual(self.request("/api/helper/qr-confirm", {"scan": good["scan"]}, helper)[0], 200)
        self.assertEqual(self.request("/api/receiver", cookie=self.owner)[1]["shop"]["alerts"], [])
        for path, body in (("/api/receiver", None), ("/api/sender", None), ("/api/bank", None), ("/api/transfers", {"payee": "rent", "amount": 100}),
                           ("/api/receiver/helper-invite", {}), ("/api/receiver/closed-today", {}), ("/api/sender/controls", {"action": "pause"})):
            with self.subTest(path=path):
                self.assertEqual(self.request(path, body, helper)[0], 401)

    def test_code_works_once_and_only_for_ten_minutes(self):
        _, code = self.join()
        self.assertEqual(self.request("/api/helper/join", {"code": code, "name": "Thief"})[0], 401)
        first = shop_helpers.invite(self.store, "canteen")["code"]
        second = shop_helpers.invite(self.store, "canteen")["code"]
        with self.assertRaises(PaymentError):
            shop_helpers.join(self.store, first, "Replaced")
        with patch("shop_helpers.time.time", return_value=time.time() + shop_helpers.INVITE_SECONDS + 1), self.assertRaises(PaymentError):
            shop_helpers.join(self.store, second, "Late")

    def test_guessing_codes_is_limited(self):
        code = shop_helpers.invite(self.store, "canteen")["code"]
        wrong = f"{(int(code) + 1) % 10**6:06}"
        answers = [self.request("/api/helper/join", {"code": wrong, "name": "Thief"})[0] for _ in range(12)]
        self.assertEqual(answers, [401] * 10 + [429] * 2)
        self.assertEqual(self.request("/api/helper/join", {"code": code, "name": "Thief"})[0], 429)
        with patch("shop_helpers.time.time", return_value=time.time() + 61):
            shop_helpers.join(self.store, code, "Ravi")

    def test_owner_can_remove_a_helper_at_once_and_only_their_own(self):
        helper, _ = self.join()
        [person] = self.request("/api/receiver", cookie=self.owner)[1]["shop"]["helpers"]
        self.assertEqual(person["name"], "Ravi")
        self.assertEqual(self.request("/api/receiver/helper-remove", {"id": person["id"]}, self.login("rent"))[0], 404)
        self.assertTrue(self.request("/api/helper", cookie=helper)[1]["joined"])
        self.assertEqual(self.request("/api/receiver/helper-remove", {"id": person["id"]}, self.owner)[0], 200)
        self.assertEqual(self.request("/api/helper", cookie=helper)[1], {"joined": False})
        self.assertEqual(self.request("/api/helper/qr-check", {"qr": GENUINE}, helper)[0], 401)

    def test_helper_can_leave_and_access_ends_after_a_month(self):
        helper, _ = self.join()
        self.assertEqual(self.request("/api/helper/leave", {}, helper)[0], 200)
        self.assertFalse(self.request("/api/helper", cookie=helper)[1]["joined"])
        token = shop_helpers.join(self.store, shop_helpers.invite(self.store, "canteen")["code"], "Ravi")
        self.assertIsNotNone(shop_helpers.helper(self.store, token))
        with patch("shop_helpers.time.time", return_value=time.time() + shop_helpers.HELPER_SECONDS + 1):
            self.assertIsNone(shop_helpers.helper(self.store, token))

    def test_limits_and_bad_input(self):
        for number in range(shop_helpers.MAX_HELPERS):
            shop_helpers.join(self.store, shop_helpers.invite(self.store, "canteen")["code"], f"Helper {number}")
        with self.assertRaisesRegex(PaymentError, "Remove one first"):
            shop_helpers.invite(self.store, "canteen")
        with self.assertRaisesRegex(PaymentError, "no shop"):
            shop_helpers.invite(self.store, "new-recipient")
        for code, name in (("123456", ""), ("123456", "x" * 31), ("123456", None), (None, "Ravi"), (123456, "Ravi"), ("", "Ravi")):
            with self.subTest(code=code, name=name), self.assertRaises(PaymentError):
                shop_helpers.join(self.store, code, name)
        self.assertEqual(self.request("/api/helper", cookie="upi_helper=" + "x" * 5000)[1], {"joined": False})

    def test_codes_and_keys_are_stored_only_as_hashes(self):
        code = shop_helpers.invite(self.store, "canteen")["code"]
        with self.store.connection() as db:
            self.assertNotIn(code, str([tuple(row) for row in db.execute("SELECT shop_id, digest FROM shop_invites")]).replace(shop_helpers.hashed(code), ""))
        token = shop_helpers.join(self.store, code, "Ravi")
        with self.store.connection() as db:
            self.assertNotIn(token, str([tuple(row) for row in db.execute("SELECT * FROM shop_helpers")]))


if __name__ == "__main__":
    unittest.main()
