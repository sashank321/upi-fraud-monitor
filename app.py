import argparse
from functools import lru_cache, partial
import gzip
from hashlib import sha256
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
from threading import Event, Thread
from urllib.parse import parse_qs, urlencode, urlsplit

from autonomous_store import AutonomousStore
import qr_safety
import second_opinions
import shop_helpers
from demo_auth import ACCOUNTS, DemoAuth
from hosted_agent import HostedModel
from laya_decisions import LayaDecisionEngine, SHADOW_POLICY
from openbot_bridge import CASE_ID, OpenBotHandler
from operations import ledger_status
from orchestration import PaymentOrchestrator
from payments import CONTEXT_SCENARIOS, ORCHESTRATION_POLICY, POLICY_VERSION, SAFETY_SIGNALS, PaymentError
from specialists import SPECIALIST_SETTINGS, SpecialistTeam


ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/ui.css": ("ui.css", "text/css; charset=utf-8"),
    "/ui.js": ("ui.js", "text/javascript; charset=utf-8"),
}


@lru_cache(maxsize=16)
def pack(path, modified):
    body = path.read_bytes()
    return body, gzip.compress(body, 9, mtime=0), f'"{sha256(body).hexdigest()[:20]}"'


def asset(filename):
    path = ROOT / "web" / filename
    return pack(path, path.stat().st_mtime_ns)


VIEWS = {"/login", "/sender", "/receiver", "/bank", "/guide", "/helper"}
PRIVATE_VIEWS = {"/sender", "/receiver", "/bank"}


def demo_url(value, port=None):
    if not value:
        return None
    url = urlsplit(value)
    if url.scheme != "http" or url.username or url.password or url.path not in {"", "/"} or url.query or url.fragment:
        raise ValueError("Use an HTTP demo origin such as http://192.168.0.10:8000.")
    address = ip_address(url.hostname or "")
    if address.version != 4 or address.is_unspecified or not address.is_private or not url.port:
        raise ValueError("The demo origin requires a private IPv4 address and an explicit port.")
    if port is not None and url.port != port:
        raise ValueError("UPI_PUBLIC_URL must match the monitor port.")
    return f"http://{address}:{url.port}"


def pilot_url(value):
    url = urlsplit(value or "")
    if (url.scheme != "https" or url.netloc != (url.hostname or "") + (f":{url.port}" if url.port else "")
            or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*", url.hostname or "")
            or url.path not in {"", "/"} or url.query or url.fragment):
        raise ValueError("Set UPI_PUBLIC_URL to a canonical HTTPS pilot origin.")
    return f"https://{url.hostname}" + (f":{url.port}" if url.port not in {None, 443} else "")


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def __init__(self, *args, store, auth, model, public_url, openbot_url, specialists=None, orchestrator=None,
                 decision_engine=None, **kwargs):
        self.store = store
        self.auth = auth
        self.model = model
        self.public_url = public_url
        self.openbot_url = openbot_url
        self.specialists = specialists
        self.orchestrator = orchestrator
        self.decision_engine = decision_engine
        self.pilot = auth.pilot
        super().__init__(*args, **kwargs)

    def send_asset(self, filename, content_type):
        """Compress once and let browsers reuse an unchanged file. This matters most on slow village connections."""
        body, packed, tag = asset(filename)
        headers = {"ETag": tag, "Vary": "Accept-Encoding", "Cache_Control": "no-cache"}
        if self.headers.get("If-None-Match") == tag:
            self.send_data(304, b"", content_type, **headers)
        elif "gzip" in self.headers.get("Accept-Encoding", ""):
            self.send_data(200, packed, content_type, Content_Encoding="gzip", **headers)
        else:
            self.send_data(200, body, content_type, **headers)

    def send_data(self, status, body, content_type, **headers):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", headers.pop("Cache_Control", "no-store"))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data, **headers):
        self.send_data(status, json.dumps(data).encode(), "application/json; charset=utf-8", **headers)

    def check_origin(self):
        if len(self.headers.get_all("Host", [])) != 1 or len(self.headers.get_all("Origin", [])) > 1:
            raise PaymentError("Request headers identify an ambiguous workspace.", 403)
        port = self.server.server_port
        host = self.headers.get("Host")
        allowed = {f"localhost:{port}", f"127.0.0.1:{port}"}
        if self.pilot:
            probe = (self.command == "GET" and self.path in {"/health", "/readyz"}
                     and ip_address(self.client_address[0]).is_loopback and host in allowed)
            if probe and self.headers.get("Origin") is None:
                return
            allowed = {urlsplit(self.public_url).netloc}
        elif self.public_url:
            allowed.add(urlsplit(self.public_url).netloc)
        if host not in allowed:
            raise PaymentError("Use the workspace URL printed by the server.", 403)
        origin = self.headers.get("Origin")
        expected = self.public_url if self.pilot else f"http://{host}"
        if (origin is not None or self.command == "POST") and origin != expected:
            raise PaymentError("Request origin does not match the workspace.", 403)

    def identity(self, role=None):
        user = self.auth.session(self.headers.get("Cookie"))
        if user is None:
            raise PaymentError("Sign in to continue.", 401)
        if role and user["role"] != role:
            raise PaymentError("This interface requires a different demo account.", 403)
        return user

    def helper(self, required=True):
        """A helper's phone holds its own key. It opens no account and cannot send money."""
        try:
            cookie = SimpleCookie(self.headers.get("Cookie") or "").get(self.helper_cookie)
        except CookieError:
            cookie = None
        person = shop_helpers.helper(self.store, cookie.value if cookie else None)
        if person is None and required:
            raise PaymentError("This phone is no longer a helper. Ask the shop owner for a new code.", 401)
        return person

    @property
    def helper_cookie(self):
        return "__Host-upi_helper" if self.pilot else "upi_helper"

    def set_helper_cookie(self, token, seconds):
        return f"{self.helper_cookie}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={seconds}" + ("; Secure" if self.pilot else "")

    def communication_models(self):
        return {
            "policy": ORCHESTRATION_POLICY if self.orchestrator else POLICY_VERSION,
            "investigator": self.model or None,
            "specialists": self.specialists.public() if self.openbot_url and self.specialists else [],
        }

    def do_GET(self):
        try:
            self.check_origin()
            url = urlsplit(self.path)
            if (self.public_url and not self.pilot and url.path in VIEWS | {"/"}
                    and self.headers["Host"] != urlsplit(self.public_url).netloc):
                # OpenBot and the demo share one browser cookie across ports of the canonical host.
                destination = self.public_url + url.path + ("?" + url.query if url.query else "")
                self.send_data(303, b"", "text/plain", Location=destination)
            elif url.path in {"/api/state", "/api/bank"}:
                self.identity("bank")
                case_id = parse_qs(url.query).get("case", [""])[0]
                state = self.store.snapshot(case_id=case_id if CASE_ID.fullmatch(case_id) else None)
                state["model"] = self.model or None
                state["openbot"] = self.openbot_url
                state["communication"] = self.communication_models()
                state["specialists"] = state["communication"]["specialists"]
                state["agents"] = self.orchestrator.agents() if self.orchestrator else []
                state["provider_health"] = self.orchestrator.pool.snapshot() if self.orchestrator else None
                state["sender_controls"] = self.store.controls()
                if self.pilot:
                    state.pop("sender_balance_reset", None)
                self.send_json(200, state)
            elif url.path == "/api/bank/operations":
                self.identity("bank")
                self.send_json(200, {"ledger": ledger_status(self.store.path), "queue": self.store.queue_status()})
            elif url.path == "/api/bank/shadow":
                self.identity("bank")
                self.send_json(200, self.store.shadow_summary(SHADOW_POLICY))
            elif url.path.startswith("/api/bank/case/"):
                self.identity("bank")
                case_id = url.path.removeprefix("/api/bank/case/")
                case = self.store.dialogue(case_id) if self.orchestrator and CASE_ID.fullmatch(case_id) else None
                if case is None:
                    raise PaymentError("Case not found.", 404)
                self.send_json(200, case)
            elif url.path == "/api/bank/feedback":
                self.identity("bank")
                self.send_json(200, self.store.review_feedback())
            elif url.path == "/api/sender":
                self.identity("sender")
                self.send_json(200, {**shop_helpers.add_payer_details(self.store, self.store.view("sender")), "retries_enabled": not self.pilot,
                                     "scenarios": [] if self.pilot else list(CONTEXT_SCENARIOS),
                                     "safety_options": SAFETY_SIGNALS, "shops": qr_safety.shops(self.store), "controls": self.store.controls(),
                                     "can_cancel": getattr(self.store, "autonomous", False)})
            elif url.path.startswith("/api/receiver/receipt/"):
                recipient = self.identity("receiver")["account"]
                reference = url.path.removeprefix("/api/receiver/receipt/").lower()
                receipt = self.store.receiver_receipt(reference, recipient) if CASE_ID.fullmatch(reference) else None
                if receipt is None:
                    raise PaymentError("No payment with this reference is recorded for this account.", 404)
                self.send_json(200, receipt)
            elif url.path == "/api/receiver":
                recipient = self.identity("receiver")["account"]
                shop = qr_safety.shop_status(self.store, recipient)
                self.send_json(200, {**self.store.view("receiver", recipient), "demo": not self.pilot,
                                     "shop": shop and {**shop, **shop_helpers.shop_details(self.store, recipient)}})
            elif url.path == "/api/helper":
                person = self.helper(required=False)
                self.send_json(200, {**shop_helpers.helper_view(self.store, person), "demo": not self.pilot} if person else {"joined": False})
            elif url.path == "/api/session":
                self.send_json(200, {"user": self.auth.session(self.headers.get("Cookie")),
                                     "allow_remember": not self.pilot,
                                     "accounts": [self.auth.identity(username) for username in ACCOUNTS]})
            elif url.path == "/api/openbot-access":
                self.identity("bank")
                self.send_data(204, b"", "text/plain")
            elif url.path == "/api/guide":
                self.send_json(200, {"agent": self.model or None,
                                     "communication": self.communication_models(),
                                     "agents": self.orchestrator.agents() if self.orchestrator else []})
            elif url.path == "/health":
                self.send_json(200, {"service": "upi-fraud-monitor", "views": sorted(VIEWS - {"/"}),
                                     "investigation_model": self.model or None, "openbot": bool(self.openbot_url),
                                     "orchestration": bool(self.orchestrator)})
            elif url.path == "/readyz":
                queue = self.store.queue_status()
                model_ready = self.decision_engine is not None and self.decision_engine.ready()
                ready = model_ready and queue["pending"] < queue["capacity"]
                self.send_json(200 if ready else 503, {"status": "ready" if ready else "unavailable"})
            elif url.path == "/favicon.ico":
                self.send_data(204, b"", "image/x-icon")
            elif url.path == "/" or url.path in PRIVATE_VIEWS:
                user = self.auth.session(self.headers.get("Cookie"))
                if user and url.path == "/" + user["role"]:
                    self.send_page()
                else:
                    destination = "/" + user["role"] if user else "/login"
                    if url.path in PRIVATE_VIEWS and (not user or user["role"] != url.path[1:]):
                        target = url.path
                        case_id = parse_qs(url.query).get("case", [""])[0]
                        if url.path == "/bank" and CASE_ID.fullmatch(case_id):
                            target += "?case=" + case_id
                        if not user:
                            destination += "?" + urlencode({"next": target})
                        else:
                            destination = "/login?" + urlencode({"next": target, "switch": 1})
                    self.send_data(303, b"", "text/plain", Location=destination)
            elif url.path in ASSETS or url.path in VIEWS:
                filename, content_type = ASSETS["/" if url.path in VIEWS else url.path]
                self.send_asset(filename, content_type)
            else:
                self.send_json(404, {"error": "Page not found."})
        except PaymentError as error:
            self.send_json(error.status, {"error": str(error)})
        except sqlite3.Error:
            logging.exception("State lookup failed")
            self.send_json(503, {"error": "The demo database is temporarily unavailable."})

    def send_page(self):
        self.send_asset(*ASSETS["/"])

    def read_payload(self):
        if self.headers.get_content_type() != "application/json":
            raise PaymentError("Send application/json.", 415)
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if self.headers.get("Transfer-Encoding") is not None or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,4}", lengths[0]):
                raise ValueError
            size = int(lengths[0])
            if not 1 <= size <= 4096:
                raise ValueError
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except TimeoutError as error:
            raise PaymentError("The request body timed out.", 408) from error
        except (ValueError, RecursionError) as error:
            raise PaymentError("Send a valid JSON object under 4 KB.") from error
        return data

    def do_POST(self):
        try:
            self.check_origin()
            data = self.read_payload()
            if self.path == "/api/login":
                remember = data.get("remember") is True
                token, user = self.auth.sign_in(data.get("username"), data.get("password"), self.headers.get("Cookie"),
                                                remember=remember)
                self.send_json(200, {"user": user}, Set_Cookie=self.auth.cookie(token, remember))
            elif self.path == "/api/session/switch":
                self.send_json(200, {"user": self.auth.switch(self.headers.get("Cookie"), data.get("username"))})
            elif self.path == "/api/logout":
                self.auth.sign_out(self.headers.get("Cookie"))
                self.send_json(200, {}, Set_Cookie=self.auth.cookie())
            elif self.path == "/api/sender/controls":
                sender = self.identity("sender")
                actor = "bank" if sender["can_switch"] else sender["username"]
                action = data.get("action")
                if action in ("resume", "limits"):
                    self.auth.check_password(actor, data.get("password"))
                self.store.change_controls(action, actor, expected_revision=data.get("revision"), limits=data.get("limits"))
                self.send_json(200, self.store.controls())
            elif self.path == "/api/sender/qr-check":
                payer = self.identity("sender")
                self.send_json(200, qr_safety.check(self.store, data.get("qr"), source="payer", scanner=payer["account"],
                                                    shop=data.get("shop")))
            elif self.path == "/api/receiver/qr-check":
                shop = self.identity("receiver")["account"]
                self.send_json(200, qr_safety.check(self.store, data.get("qr"), source="shop", scanner=shop, shop=shop))
            elif self.path == "/api/receiver/qr-confirm":
                qr_safety.confirm_counter(self.store, self.identity("receiver")["account"], data.get("scan"))
                self.send_json(200, {})
            elif self.path == "/api/receiver/closed-today":
                qr_safety.close_today(self.store, self.identity("receiver")["account"])
                self.send_json(200, {})
            elif self.path == "/api/receiver/helper-invite":
                self.send_json(200, shop_helpers.invite(self.store, self.identity("receiver")["account"]))
            elif self.path == "/api/receiver/helper-remove":
                shop_helpers.remove(self.store, self.identity("receiver")["account"], data.get("id"))
                self.send_json(200, {})
            elif self.path == "/api/helper/join":
                token = shop_helpers.join(self.store, data.get("code"), data.get("name"))
                self.send_json(200, {}, Set_Cookie=self.set_helper_cookie(token, shop_helpers.HELPER_SECONDS))
            elif self.path == "/api/helper/leave":
                person = self.helper()
                shop_helpers.remove(self.store, person["shop_id"], person["id"])
                self.send_json(200, {}, Set_Cookie=self.set_helper_cookie("", 0))
            elif self.path == "/api/helper/qr-check":
                person = self.helper()
                self.send_json(200, qr_safety.check(self.store, data.get("qr"), source="shop", scanner="helper:" + person["id"], shop=person["shop_id"]))
            elif self.path == "/api/helper/qr-confirm":
                qr_safety.confirm_counter(self.store, self.helper()["shop_id"], data.get("scan"))
                self.send_json(200, {})
            elif self.path == "/api/sender/safety-reports":
                self.identity("sender")
                if not getattr(self.store, "autonomous", False):
                    raise PaymentError("Safety reports require the automated workspace.", 409)
                keys = self.headers.get_all("Idempotency-Key", [])
                if len(keys) != 1:
                    raise PaymentError("Send exactly one Idempotency-Key for the report.")
                self.send_json(200, self.store.report_concern(data.get("payee"), data.get("safety_signals"), keys[0]))
            elif self.path == "/api/transfers":
                sender = self.identity("sender")
                keys = self.headers.get_all("Idempotency-Key", [])
                if len(keys) != 1:
                    raise PaymentError("Send exactly one Idempotency-Key for the payment.")
                if self.pilot and data.get("scenario", "usual") != "usual":
                    raise PaymentError("Simulated situations are disabled in pilot mode.", 403)
                answers = data.get("answers", {})
                if not isinstance(answers, dict):
                    raise PaymentError("Send the confirmation answers as an object.")
                device_confirmed = False
                if answers.get("password") is not None:
                    self.auth.check_password("bank" if sender["can_switch"] else sender["username"], answers["password"])
                    device_confirmed = True
                transfer_id, created = self.store.transfer(
                    data.get("payee"), data.get("amount"), keys[0], answers=answers, device_confirmed=device_confirmed,
                    safety_signals=data.get("safety_signals"), scenario=data.get("scenario", "usual"), scan=data.get("scan"),
                )
                self.send_json(201 if created else 200, {"id": transfer_id})
            elif self.path.startswith("/api/transfers/") and self.path.endswith("/cancel"):
                sender = self.identity("sender")
                transfer_id = self.path.removeprefix("/api/transfers/").removesuffix("/cancel")
                if not CASE_ID.fullmatch(transfer_id) or not getattr(self.store, "autonomous", False):
                    raise PaymentError("Payment not found.", 404)
                self.store.cancel_pending(transfer_id, "bank" if sender["can_switch"] else sender["username"])
                self.send_json(200, {"id": transfer_id, "status": "cancelled"})
            elif self.path.startswith("/api/transfers/") and self.path.endswith("/retry"):
                sender = self.identity("sender")
                if self.pilot:
                    raise PaymentError("Submit a new payment for screening.", 403)
                original_id = self.path.removeprefix("/api/transfers/").removesuffix("/retry")
                if not CASE_ID.fullmatch(original_id) or not getattr(self.store, "autonomous", False):
                    raise PaymentError("Payment not found.", 404)
                actor = "bank" if sender["can_switch"] else sender["username"]
                transfer_id, created = self.store.retry_reversed(
                    original_id, data.get("payee"), data.get("amount"), data.get("confirmed"), actor,
                )
                self.send_json(201 if created else 200, {"id": transfer_id,
                                                        "status": self.store.investigation_case(transfer_id)["status"]})
            elif self.path.startswith("/api/bank/case/") and self.path.endswith("/second-opinion"):
                bank = self.identity("bank")
                case_id = self.path.removeprefix("/api/bank/case/").removesuffix("/second-opinion")
                if not self.orchestrator or not CASE_ID.fullmatch(case_id):
                    raise PaymentError("Case not found.", 404)
                second_opinions.request(self.store, case_id, bank["username"])
                self.send_json(202, {"status": "waiting"})
            elif self.path == "/api/bank/reset-sender-balance":
                bank = self.identity("bank")
                if self.pilot:
                    raise PaymentError("Balance adjustments are disabled in pilot mode.", 403)
                self.send_json(200, self.store.reset_sender_balance(bank["username"], data.get("expected_available")))
            elif self.path.startswith("/api/reviews/"):
                self.identity("bank")
                transfer_id = self.path.removeprefix("/api/reviews/")
                self.store.resolve(transfer_id, data.get("action"), data.get("note"), data.get("verified"))
                self.send_json(200, {"id": transfer_id})
            else:
                self.send_json(404, {"error": "Endpoint not found."})
        except PaymentError as error:
            headers = {"Retry_After": "5"} if error.status == 503 else {}
            self.send_json(error.status, {"error": str(error), **getattr(error, "details", {})}, **headers)
        except sqlite3.Error:
            logging.exception("Payment operation failed")
            self.send_json(503, {"error": "The demo database is temporarily unavailable."})


def work_until_stopped(stop, task, interval):
    while not stop.is_set():
        try:
            if task() is True:  # A payment was claimed. Drain queued jobs before sleeping.
                continue
        except Exception:
            logging.exception("Background task failed")
        stop.wait(interval)


AGENT_SETTINGS = {"UPI_LLM_BASE_URL", "UPI_LLM_MODEL", "UPI_LLM_API_KEY", "UPI_OPENBOT_TOKEN", "UPI_LAYA_URL"} | SPECIALIST_SETTINGS


def load_config(path):
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, separator, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if separator and name in AGENT_SETTINGS:
            if len(value) >= 2 and value[0] in {"'", '"'} and value[-1] == value[0]:
                value = value[1:-1]
            os.environ.setdefault(name, value)


def serve(database, port, bind, ag_ui_port, ag_ui_internal, public_url=None, signins=None, *, mode="demo"):
    pilot = mode == "pilot"
    if pilot and (ag_ui_port is not None or signins is None):
        raise ValueError("The HTTPS pilot requires dedicated sign-ins and does not expose an AG-UI listener.")
    public_url = pilot_url(public_url) if pilot else demo_url(public_url, port)
    openbot_url = None if pilot else demo_url(os.getenv("UPI_OPENBOT_PUBLIC_URL"))
    store = AutonomousStore(database)
    if pilot:
        integrity = ledger_status(store.path, integrity_check=True)
        if not (integrity["balanced"] and integrity["integrity_ok"]):
            raise RuntimeError("Pilot ledger verification failed. Inspect the ledger before starting payment workers.")
    auth = DemoAuth(store, signins if signins else database.with_suffix(".signins.json"), pilot=pilot)
    model = HostedModel.from_environment()
    specialists = SpecialistTeam()
    decision_engine = LayaDecisionEngine.from_environment()
    orchestrator = PaymentOrchestrator(store, model, specialists, decision_engine)
    specialists.pool = orchestrator.pool
    token_setting = "UPI_OPENBOT_BRIDGE_TOKEN" if ag_ui_internal else "UPI_OPENBOT_TOKEN"
    token = os.getenv(token_setting, "").strip()
    if ag_ui_port is not None and len(token) < 32:
        raise ValueError(f"Set a private {token_setting} with at least 32 characters for the AG-UI endpoint.")

    stop = Event()
    handler = partial(Handler, store=store, auth=auth, model=model.model if model else None,
                      public_url=public_url, openbot_url=openbot_url, specialists=specialists,
                      orchestrator=orchestrator, decision_engine=decision_engine)
    with ThreadingHTTPServer((bind, port), handler) as server:
        Thread(target=orchestrator.pool.probe, daemon=True).start()
        bridge = None
        if ag_ui_port is not None:
            agent_handler = partial(OpenBotHandler, store=store, investigator=None,
                                    token=token,
                                    bank_url=(public_url or f"http://127.0.0.1:{server.server_port}") + "/bank",
                                    specialists=specialists)
            bridge = ThreadingHTTPServer(("0.0.0.0" if ag_ui_internal else "127.0.0.1", ag_ui_port),
                                         agent_handler)
            Thread(target=bridge.serve_forever, daemon=True).start()
        Thread(target=work_until_stopped, args=(stop, store.expire, 1), daemon=True).start()
        Thread(target=work_until_stopped,
               args=(stop, orchestrator.run_next, 0.2), daemon=True).start()
        for opinion in (orchestrator.advise_next, orchestrator.opinion_next):
            Thread(target=work_until_stopped, args=(stop, opinion, 0.5), daemon=True).start()
        Thread(target=work_until_stopped, args=(stop, auth.purge, 3600), daemon=True).start()
        print(f"UPI Fraud Monitor is running at {public_url or f'http://127.0.0.1:{server.server_port}'}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            if bridge:
                bridge.shutdown()
                bridge.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the local UPI Fraud Monitor demo.")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "demo.sqlite3")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--config", type=Path, default=ROOT / "data" / "openbot.env")
    parser.add_argument("--bind", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
    parser.add_argument("--public-url", help="Demo address reachable by your team on the LAN")
    parser.add_argument("--signins", type=Path, help="Private demo credential file")
    parser.add_argument("--ag-ui-port", type=int)
    parser.add_argument("--ag-ui-internal", action="store_true", help="Use the authenticated bridge on the unpublished Docker network")
    parser.add_argument("--mode", choices=("demo", "pilot"), default="demo")
    args = parser.parse_args()
    load_config(args.config)
    public_url = args.public_url or os.getenv("UPI_PUBLIC_URL")
    bind = "0.0.0.0" if public_url else args.bind
    serve(args.db, args.port, bind, args.ag_ui_port, args.ag_ui_internal, public_url, args.signins, mode=args.mode)
