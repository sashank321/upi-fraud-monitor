// Optional local test of the questions a payer sees. Needs Playwright, Chrome and a fresh web bundle.
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const path = require("node:path");

const server = spawn(process.env.PYTHON || "python", ["-u", "-c", `
from functools import partial
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
from app import Handler, work_until_stopped
from autonomous_store import AutonomousStore
from demo_auth import DemoAuth
from operations import ledger_status
from orchestration import PaymentOrchestrator
with TemporaryDirectory() as folder:
    store = AutonomousStore(Path(folder) / "test.sqlite3", cooling_seconds=6)
    auth = DemoAuth(store, Path(folder) / "signins.json")
    # No AI service at all: rules and the payer's answers must be enough.
    worker = PaymentOrchestrator(store, None, SimpleNamespace(models={}), None)
    stop = Event()
    for task, wait in ((store.expire, .3), (partial(worker.run_next, "screening"), .1), (partial(worker.run_next, "deliberating"), .1)):
        Thread(target=work_until_stopped, args=(stop, task, wait), daemon=True).start()
    handler = partial(Handler, store=store, auth=auth, model=None, public_url=None, openbot_url=None, orchestrator=worker)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        print(json.dumps([server.server_port, json.loads((Path(folder) / "signins.json").read_text())]))
        input()
        stop.set()
        server.shutdown()
        state = ledger_status(store.path)
        assert state["balanced"] and not state["reserved_paise"]
`], { cwd: path.join(__dirname, ".."), stdio: ["pipe", "pipe", "ignore"], windowsHide: true });

async function run() {
  const ended = once(server, "exit");
  const errors = [];
  let browser;
  try {
    const [line] = await once(createInterface({ input: server.stdout }), "line");
    const [port, passwords] = JSON.parse(line);
    const origin = "http://127.0.0.1:" + port;
    browser = await chromium.launch({ channel: "chrome", headless: true });
    const context = await browser.newContext({ viewport: { width: 360, height: 740 } });
    const page = await context.newPage();
    page.setDefaultTimeout(9000);
    page.on("pageerror", (error) => errors.push(error.message));
    await page.addInitScript(() => { window.spoken = []; speechSynthesis.getVoices = () => [{ lang: "en-IN" }, { lang: "hi-IN" }];
      speechSynthesis.speak = (item) => window.spoken.push(item.text); window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } }; });
    // A lost first request must not strand anyone on an empty page.
    let lost = 0;
    await page.route("**/api/session", (route) => lost++ ? route.continue() : route.abort());
    await page.goto(origin + "/login?account=sender");
    await page.locator("#username").selectOption("sender");
    await page.locator("#password").fill(passwords.sender);
    await page.locator(".access-form button").click();
    const account = async () => (await (await page.request.get(origin + "/api/sender")).json()).account;
    const fits = async () => assert(await page.evaluate(() => [...document.querySelectorAll("dialog[open] .modal-box, html")].every((item) => item.scrollWidth <= item.clientWidth + 1)));
    async function pay(name, amount, situation) {
      if (await page.locator(".payment-receipt").count()) await page.locator(".payment-receipt > button.quiet").last().click();
      await page.locator("label.recipient-option").filter({ hasText: name }).click();
      await page.locator("#amount").fill(amount);
      if (situation) { await page.getByText(/Simulated situation/).click(); await page.locator("#scenario").selectOption(situation); }
      await page.locator(".transfer-form .primary").click();
      await page.getByRole("slider").press("End");
      await page.getByRole("slider").press("Enter");
    }
    await pay("Campus Canteen", "450");
    await page.getByText("Payment sent", { exact: true }).waitFor();
    assert.equal(await page.locator("#payer-question").count(), 0);

    await pay("Campus Canteen", "45000");
    await page.getByRole("heading", { name: "Stop and check" }).waitFor();
    await page.getByText(/This is about 9\d times what you usually pay/).waitFor();
    assert.match((await page.evaluate(() => window.spoken)).at(-1), /Is anyone telling you to make this payment/);
    await fits();
    assert.equal((await account()).available, 10000000 - 45000);
    await page.getByRole("button", { name: "Yes, or I am not sure" }).click();
    await page.getByRole("heading", { name: "Do not pay. End the call." }).waitFor();
    await page.getByRole("button", { name: "Report and block this account" }).click();
    assert.equal(await page.getByLabel("Recipient to report").inputValue(), "canteen");
    await page.getByRole("button", { name: "Go back" }).click();
    assert.equal((await account()).available, 10000000 - 45000);
    console.log("Pressured payer: warned, told to stop, offered a report, and no money moved");

    await pay("Campus Canteen", "45000");
    await page.getByRole("button", { name: "No. This is my own decision" }).click();
    await page.getByText(/it waits before it is sent/).first().waitFor();
    await page.locator(".payment-receipt").getByRole("button", { name: "Cancel payment" }).click();
    await page.getByRole("button", { name: "Confirm cancellation" }).click();
    await page.getByText("Money returned", { exact: true }).waitFor();
    assert.equal((await account()).available, 10000000 - 45000);
    await pay("Greenview Rentals", "30000");
    await page.getByRole("button", { name: "No. This is my own decision" }).click();
    await page.getByText("Payment sent", { exact: true }).waitFor({ timeout: 15000 });
    console.log("Large honest payment: waits, can be cancelled, then arrives with no AI service running");

    await pay("Campus Canteen", "40", "new_device");
    await page.locator("#new-phone-password").fill("not the password");
    await page.locator(".payer-question .primary").click();
    await page.getByText(/Check your demo username and password/).waitFor();
    await page.locator("#new-phone-password").fill(passwords.sender);
    await page.locator(".payer-question .primary").click();
    // Several recent payments also make this one unusual, so both questions may apply.
    await page.getByText("Payment sent", { exact: true }).waitFor();
    assert(!(await page.evaluate(() => JSON.stringify({ ...sessionStorage, ...localStorage }))).includes(passwords.sender));
    console.log("New phone: a wrong password is refused, the right one pays, and it is never stored");

    await pay("New recipient", "40", "reported_account");
    await page.getByText("3 people reported this account as a scam.").waitFor();
    await page.getByRole("button", { name: "No. This is my own decision" }).click();
    await page.getByText("Money returned", { exact: true }).waitFor();
    const returned = page.locator(".payer-row").first();
    assert.equal(await returned.getByRole("button", { name: "Try again" }).count(), 0);

    await page.locator(".payer-row").filter({ hasText: "Greenview" }).getByRole("button", { name: "Something wrong?" }).click();
    await page.getByText(/Call 1930, the national cyber fraud helpline/).waitFor();
    await page.getByText(/simulated money. Do not call 1930/).waitFor();
    await fits();
    await page.getByRole("button", { name: "Close", exact: true }).click();
    for (const name of ["हिन्दी", "తెలుగు"]) {
      await page.locator(".page-heading").getByRole("button", { name }).click();
      const english = await page.evaluate(() => [...document.querySelectorAll(".page-heading h1, .page-heading p, .payment-composer *, .payer-row *, .wallet-card *, .timeline > h2")]
        .filter((item) => !item.children.length && !item.closest(".demo-situation, .transfer-identity, .recipient-option") && !["INPUT", "OPTION"].includes(item.tagName) && /[A-Za-z]{4,}/.test(item.textContent.replace(/Campus Canteen|New recipient|Greenview Rentals/g, "")))
        .map((item) => item.textContent.trim()));
      assert.deepEqual([...new Set(english)].filter((text) => !/^(\d|·)/.test(text)), [], name);
      await fits();
    }
    await page.locator(".page-heading").getByRole("button", { name: "English" }).click();
    await context.setOffline(true);
    await page.getByText(/No internet. What you see may be old/).waitFor();
    await context.setOffline(false);
    await page.getByText(/No internet. What you see may be old/).waitFor({ state: "detached" });
    console.log("Reported account, scam help, three languages and a lost connection passed");
    assert.deepEqual(errors, []);
  } finally {
    server.stdin.end("\n");
    await browser?.close();
    assert.equal((await ended)[0], 0);
  }
}
run().catch((error) => { console.error(error); process.exitCode = 1; });
