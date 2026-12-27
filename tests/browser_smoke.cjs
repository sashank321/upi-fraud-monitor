// Optional local smoke test. Needs Playwright, Chrome and a freshly built web bundle.
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const path = require("node:path");

// Keep the simulated ledger, logins and server inside this test. No external model calls.
const server = spawn(process.env.PYTHON || "python", ["-u", "-c", `
from functools import partial
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from app import Handler
from autonomous_store import AutonomousStore
from laya_decisions import LayaDecisionEngine, MODEL, REVISION
from demo_auth import DemoAuth
from orchestration import PaymentOrchestrator
from types import SimpleNamespace
import time
from tempfile import TemporaryDirectory
from operations import ledger_status
with TemporaryDirectory() as folder:
    store = AutonomousStore(Path(folder) / "test.sqlite3")
    login = Path(folder) / "test.signins.json"
    auth = DemoAuth(store, login)
    with store.transaction() as db:
        db.executemany("INSERT INTO prior_payments VALUES (?, 'rent', 45000, ?)",
                       [(f"shopper-{i}", time.time() - day * 86400 - 300)
                        for day in (0, 2, 4) for i in range(6)])
    ref, _ = store.transfer("rent", 45000, "reversal")
    _, token = store.claim_run()
    result = {"model": MODEL, "revision": REVISION,
              "answer": {"choice": "clear", "probabilities": {"clear": 0.8, "hold": 0.2}}}
    screen = LayaDecisionEngine.validate(result, "screen", store.dialogue(ref))
    store.publish_turn(ref, token, dict(screen, audience="Review"))
    _, token = store.claim_run("deliberating")
    store.publish_turn(ref, token, dict(stage="final", agent="system", model=None, audience="Ledger",
                                       decision="reverse", summary="Test reversal."))
    outside, _ = store.transfer("new-recipient", 500000, "outside-model-range")
    _, token = store.claim_run("screening")
    screen = LayaDecisionEngine.validate(result, "screen", store.dialogue(outside))
    assert screen["decision"] == "hold" and screen["assessment"]["risk"]["unavailable"] == "amount"
    store.publish_turn(outside, token, dict(screen, audience="Review"))
    store.cancel_pending(outside, "sender")
    handler = partial(Handler, store=store, auth=auth, model=None, public_url=None, openbot_url=None,
                      orchestrator=PaymentOrchestrator(store, None, SimpleNamespace(models={})))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        credentials = json.loads(login.read_text())
        print(json.dumps([server.server_port, credentials["sender"], credentials["bank"], ref, outside]))
        input()
        server.shutdown()
        assert ledger_status(store.path)["balanced"]
`], { cwd: path.join(__dirname, ".."), stdio: ["pipe", "pipe", "inherit"], windowsHide: true });

async function run() {
  let browser;
  const ended = once(server, "exit");
  try {
    const [line] = await once(createInterface({ input: server.stdout }), "line");
    const [port, password, bankPassword, reference, outside] = JSON.parse(line);
    const origin = "http://127.0.0.1:" + port;
    browser = await chromium.launch({channel: "chrome", headless: true});
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    page.setDefaultTimeout(8000);
    await page.goto(origin + "/login?account=sender");
    await page.locator("#username").selectOption("sender");
    await page.locator("#password").fill(password);
    await page.locator(".access-form button").click();
    await page.getByText(/Report without paying/).click();
    await page.getByLabel("Recipient to report").selectOption("new-recipient");
    await page.locator("dialog[open] input[type=checkbox]").first().check();
    assert(await page.locator("dialog[open] .modal-box").evaluate(el => el.scrollWidth <= el.clientWidth + 1));
    await page.getByText("Report and stop payments", {exact: true}).click();
    await page.getByText(/Report recorded for New recipient/).waitFor();
    await page.reload();
    await page.locator("label.recipient-option").filter({hasText:"New recipient"}).click();
    await page.getByText(/paused after a safety report/).waitFor();
    assert(await page.getByRole("button", { name: /Review payment/ }).isDisabled());
    await page.locator("label.recipient-option").filter({hasText:"Campus Canteen"}).click();
    await page.locator("#amount").fill("40");
    await page.getByRole("button", { name: /Review payment/ }).click();
    const slider = page.getByRole("slider");
    await slider.press("End");
    await slider.press("Enter");
    await page.getByText("Payment sent", {exact:true}).waitFor();
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    console.log("Phone: report without paying, reload, recipient pause and ordinary payment passed");
    await page.setViewportSize({width: 1366, height: 850});
    await page.getByRole("button", {name:"Try again", exact:true}).click();
    await page.locator("#retry-amount").fill("450");
    await page.locator("dialog[open] input[type=checkbox]").check();
    await page.getByText("Confirm & resubmit").click();
    await page.getByText("Payment in progress", {exact:true}).waitFor();
    await page.locator(".payment-receipt").getByText("Report a scam").click();
    assert.equal(await page.getByLabel("Recipient to report").inputValue(), "rent");
    await page.locator("dialog[open] input[type=checkbox]").first().check();
    await page.getByText("Report and stop payments", {exact:true}).click();
    await page.getByText(/1 pending payment stopped/).waitFor();
    await page.getByText("Money returned", {exact:true}).waitFor();
    await page.locator(".payment-receipt").getByText(/Your scam report stopped this payment/).waitFor();
    const state = await (await page.request.get(origin + "/api/sender")).json();
    assert.equal(state.account.available, 10000000 - 4000);
    assert.equal(state.account.reserved, 0);
    assert.equal(state.transfers.length, 4);
    const bank = await browser.newPage({viewport: {width: 1366, height: 850}});
    bank.on("pageerror", error => errors.push(error.message));
    bank.setDefaultTimeout(8000);
    await bank.goto(origin + "/login?next=/bank?case=" + reference);
    await bank.locator("#username").selectOption("bank");
    await bank.locator("#password").fill(bankPassword);
    await bank.locator(".access-form button").click();
    await bank.getByText("Recipient traffic at the same time of day").waitFor();
    const risk = bank.getByRole("region", {name: "Synthetic risk estimate"});
    await risk.getByText("Simulated risk estimate").waitFor();
    assert.match(await risk.locator(".risk-score strong").innerText(), /%$/);
    await risk.getByText("How to read this score").click();
    await risk.getByText(/synthetic-risk-/).waitFor();
    await bank.getByText(/0 · 6 · 0 · 6 · 0 · 0 · 0/).waitFor();
    console.log("Bank: matched half-hour recipient counts displayed");
    await bank.goto(origin + "/bank?case=" + outside);
    await bank.getByText(/Risk estimate unavailable.*outside the model/).waitFor();
    assert.equal(await risk.count(), 0);
    console.log("Bank: out-of-range transfer explains the missing estimate with no stale score");
    assert.deepEqual(errors, []);
    console.log("Desktop: retry, pending report, receipt, balances and ledger checks passed");
  } finally {
    server.stdin.end("\n");
    if (browser) await browser.close();
    assert.equal((await ended)[0], 0);
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
