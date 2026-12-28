// Optional local test of the bank's AI second opinion. Needs Playwright, Chrome and a fresh web bundle. Reviewers are stand-ins.
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const path = require("node:path");

const server = spawn(process.env.PYTHON || "python", ["-u", "-c", `
import sys; sys.path.insert(0, "tests")
from functools import partial
from http.server import ThreadingHTTPServer
import json, time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
from app import Handler, work_until_stopped
from autonomous_store import AutonomousStore
from demo_auth import DemoAuth
from operations import ledger_status
from orchestration import COORDINATOR, PaymentOrchestrator, REVIEW_ORDER
from test_autonomy import Provider
with TemporaryDirectory() as folder:
    store = AutonomousStore(Path(folder) / "test.sqlite3")
    auth = DemoAuth(store, Path(folder) / "signins.json")
    broken = Event()
    broken.set()
    def vote(agent, choices):
        time.sleep(.4)
        if agent == "case-brief" and broken.is_set():
            broken.clear()
            return "invalid"
        return "settle"
    # Every reviewer would release a payment that the rules returned.
    agents = {agent: Provider(agent, partial(vote, agent)) for agent in REVIEW_ORDER}
    worker = PaymentOrchestrator(store, agents[COORDINATOR], SimpleNamespace(models={k: v for k, v in agents.items() if k != COORDINATOR}), None)
    worker.pool.candidates["case-brief"] = worker.pool.candidates["case-brief"][:1]
    clock = [0.0]
    worker.pool.clock = lambda: clock[0]
    returned, _ = store.transfer("new-recipient", 70000, "returned", scenario="reported_account", answers={"own_choice": True})
    paid, _ = store.transfer("canteen", 45000, "paid")
    stop = Event()
    for task in (worker.run_next, worker.advise_next, worker.opinion_next):
        Thread(target=work_until_stopped, args=(stop, task, .1), daemon=True).start()
    handler = partial(Handler, store=store, auth=auth, model=None, public_url=None, openbot_url=None, orchestrator=worker)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        print(json.dumps([server.server_port, json.loads((Path(folder) / "signins.json").read_text())["bank"], returned, paid]))
        input()
        clock[0] = 100.0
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
    const [port, password, returned, paid] = JSON.parse(line);
    const origin = "http://127.0.0.1:" + port;
    browser = await chromium.launch({ channel: "chrome", headless: true });
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    page.setDefaultTimeout(9000);
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(origin + "/login?next=/bank?case=" + returned);
    await page.locator("#username").selectOption("bank");
    await page.locator("#password").fill(password);
    await page.locator(".access-form button").click();
    const money = async () => { const bank = await (await page.request.get(origin + "/api/bank")).json(); return JSON.stringify([bank.accounts, bank.transfers.map((item) => [item.id, item.status, item.resolved_at])]); };
    await page.getByText(/Fixed rules returned this payment: Other people recently reported this recipient account/).first().waitFor();
    await page.getByText(/Six AI reviewers can say what they think/).waitFor();
    assert.equal(await page.locator(".review-flow").count(), 0);
    const before = await money();
    await page.getByRole("button", { name: "Ask six AI reviewers" }).click();
    await page.getByText(/The reviewers are reading the evidence/).waitFor();
    await page.getByText(/Some reviewers did not answer/).waitFor();
    server.stdin.write("\n");
    await page.getByRole("button", { name: "Ask the missing reviewers again" }).click();
    await page.getByText(/Would release. This differs from the rules, and the rules’ decision stands/).waitFor();
    await page.locator(".review-flow li.review-settle").nth(5).waitFor();
    assert.equal(await page.getByText(/Some reviewers did not answer/).count(), 0);
    assert.equal(await page.locator(".review-flow li.review-settle").count(), 6);
    assert.equal(await page.getByRole("button", { name: /Ask (six|the missing)/ }).count(), 0);
    assert.equal(await money(), before);
    if (process.env.QR_SHOTS) await page.locator(".review-team").screenshot({ path: path.join(process.env.QR_SHOTS, "second-opinion.png") });
    await page.locator(".review-flow button").first().click();
    await page.locator(".thread-selected").getByText("Opinion · Would release").waitFor();
    console.log("Second opinion: six reviewers disagree, one outage is repaired, and the returned payment does not change");
    await page.goto(origin + "/bank?case=" + paid);
    await page.getByText(/Fixed rules found nothing unusual/).first().waitFor();
    await page.getByRole("button", { name: "Ask six AI reviewers" }).click();
    await page.locator(".opinion-summary").getByText("Would release", { exact: true }).waitFor();
    assert.equal(await page.locator(".opinion-differs").count(), 0);
    await page.setViewportSize({ width: 360, height: 740 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "No sideways scrolling");
    assert.deepEqual(errors, []);
    console.log("Second opinion: works on a credited payment and on a phone");
  } finally {
    server.stdin.write("\n");
    server.stdin.end("\n");
    await browser?.close();
    assert.equal((await ended)[0], 0);
  }
}
run().catch((error) => { console.error(error); process.exitCode = 1; });
