// Optional local test of the ideas taken from published studies: shop sign, helper phone, clear exits and practice. Needs Playwright, Chrome and a fresh web bundle.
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
    async function phone(url) {
      const page = await (await browser.newContext({ viewport: { width: 360, height: 740 } })).newPage();
      page.setDefaultTimeout(9000);
      page.on("pageerror", (error) => errors.push(error.message));
      await page.addInitScript(() => { window.spoken = []; speechSynthesis.getVoices = () => [{ lang: "en-IN" }, { lang: "hi-IN" }, { lang: "te-IN" }];
        speechSynthesis.speak = (item) => window.spoken.push(item.text); window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } }; });
      await page.goto(origin + url);
      return page;
    }
    async function open(username) {
      const page = await phone("/login?account=" + username);
      await page.locator("#username").selectOption(username);
      await page.locator("#password").fill(passwords[username]);
      await page.locator(".access-form button").click();
      return page;
    }
    const fits = async (page) => assert(await page.evaluate(() => [...document.querySelectorAll("dialog[open] .modal-box, html")].every((item) => item.scrollWidth <= item.clientWidth + 1)), "No sideways scrolling");
    const shoot = async (page, name, where) => { if (process.env.QR_SHOTS) await (where ? page.locator(where) : page).screenshot({ path: path.join(process.env.QR_SHOTS, name + ".png") }); };
    const [shop, payer] = [await open("canteen"), await open("sender")];
    async function pay(name, amount) {
      if (await payer.locator(".payment-receipt").count()) await payer.locator(".payment-receipt > button.quiet").last().click();
      await payer.locator("label.recipient-option").filter({ hasText: name }).click();
      await payer.locator("#amount").fill(amount);
      await payer.locator(".transfer-form .primary").click();
      await payer.getByRole("slider").press("End");
      await payer.getByRole("slider").press("Enter");
    }
    const sign = (page, where) => page.locator(`${where} .shop-sign-picture`).innerText();

    // The sign appears only on money that arrived, and only the real shop has the same one.
    await payer.locator("label.recipient-option").first().waitFor();
    assert.equal(await payer.locator(".shop-sign-picture").count(), 0);
    const today = await sign(shop, ".shop-sign");
    await pay("Campus Canteen", "40");
    await payer.getByText("Payment sent", { exact: true }).waitFor();
    assert.equal(await sign(payer, ".show-shop"), today);
    assert.doesNotMatch(await payer.locator(".show-shop").innerText(), /99,9|balance/i);
    await payer.locator(".show-shop").scrollIntoViewIfNeeded();
    await shoot(payer, "show-shop", ".show-shop");
    await payer.locator("label.recipient-option, .payment-receipt").first().waitFor();
    await payer.locator(".payment-receipt > button.quiet").last().click();
    await payer.locator("label.recipient-option").filter({ hasText: "New recipient" }).click();
    await payer.getByText("! You have not paid them before").first().waitFor();
    await payer.locator("label.recipient-option").filter({ hasText: "Campus Canteen" }).click();
    assert.equal(await payer.locator(".recipient-warning").count(), 0);
    await pay("New recipient", "40");
    // A customer fooled by a pasted code believes this is the shop, so they confirm.
    await payer.getByRole("button", { name: "No. This is my own decision" }).click();
    await payer.getByText("Payment sent", { exact: true }).waitFor();
    assert.notEqual(await sign(payer, ".show-shop"), today);
    await shop.getByRole("button", { name: /The customer’s sign is different/ }).click();
    await shop.locator("dialog[open]").getByText("A scammer’s code pasted over it").click();
    await shop.getByText(/Danger! This is not your code/).waitFor();
    await shop.locator("dialog[open]").getByRole("button", { name: "Close" }).click();
    console.log("Shop sign: matches after a real payment, differs when the money went elsewhere, and leads to the counter check");

    await shop.getByRole("button", { name: /Add a helper’s phone/ }).click();
    const code = await shop.locator(".helper-code strong").innerText();
    await shoot(shop, "helper-code", ".helper-phones");
    const helper = await phone("/helper");
    await helper.locator("#helper-code").fill("000 000");
    await helper.locator("#helper-name").fill("Ravi");
    await helper.getByRole("button", { name: "Start helping" }).click();
    await helper.getByText(/This code is wrong or has expired/).waitFor();
    await helper.locator("#helper-code").fill(code);
    await helper.getByRole("button", { name: "Start helping" }).click();
    await helper.getByText("You are helping at Campus Canteen").waitFor();
    await shop.locator(".helper-phones li").getByText("Ravi").waitFor();
    assert.equal(await shop.locator(".helper-code").count(), 0);
    assert.equal(await sign(helper, ".shop-sign"), today);
    await helper.getByText(/Danger! Another person's code is at your shop/).waitFor();
    await helper.getByRole("button", { name: /Turn on voice/ }).click();
    await pay("Campus Canteen", "55");
    await helper.waitForFunction(() => window.spoken.includes("55 rupees received."));
    assert.doesNotMatch(await helper.locator("main").innerText(), /balance ₹|₹99|₹95|Demo payer/);
    await fits(helper);
    await shoot(helper, "helper-phone");
    for (const [name, text] of [["हिन्दी", /आप Campus Canteen में मदद कर रहे हैं/], ["తెలుగు", /మీరు Campus Canteen లో సహాయం చేస్తున్నారు/]]) {
      await helper.getByRole("button", { name }).click();
      await helper.getByText(text).waitFor();
      const english = await helper.evaluate(() => [...document.querySelectorAll("main :is(button, p, strong, small, h2, span)")].filter((item) => !item.children.length && !item.closest(".qr-languages") && /[A-Za-z]{4,}/.test(item.textContent.replace(/Campus Canteen|New recipient/g, ""))).map((item) => item.textContent));
      assert.deepEqual(english, [], name);
      await fits(helper);
    }
    shop.on("dialog", (dialog) => dialog.accept());
    await shop.locator(".helper-phones li button").click();
    await helper.locator("#helper-code").waitFor();
    console.log("Helper phone: pairs once, hears payments, sees no balance, and loses access when removed");

    await pay("Campus Canteen", "45000");
    await payer.getByRole("heading", { name: "Stop and check" }).waitFor();
    await fits(payer);
    await payer.locator(".payer-ask").scrollIntoViewIfNeeded();
    await shoot(payer, "clear-exits");
    await payer.getByRole("button", { name: /Save for later/ }).click();
    await payer.locator(".saved-payments").getByText("Saved. Not paid").waitFor();
    const account = async () => (await (await payer.request.get(origin + "/api/sender")).json()).account;
    assert.equal((await account()).available, 10000000 - 13500);
    await payer.reload();
    await payer.locator(".saved-payments").getByRole("button", { name: "Open" }).click();
    assert.equal(await payer.locator("#amount").inputValue(), "45000");
    await payer.locator(".transfer-form .primary").click();
    await payer.getByRole("slider").press("End");
    await payer.getByRole("slider").press("Enter");
    await payer.getByRole("button", { name: "Yes, or I am not sure" }).click();  // Saving it did not skip the question.
    await payer.getByText(/Call your bank on the number printed on your card/).waitFor();
    await payer.getByRole("button", { name: /Close. No money was sent/ }).click();
    assert.equal((await account()).available, 10000000 - 13500);
    console.log("Clear exits: saved for later without paying, still asked when opened again");

    for (const page of [payer, shop]) {
      await page.reload();
      await page.getByRole("button", { name: /Practise spotting scams/ }).click();
      let right = 0;
      for (let step = 0; step < 6; step += 1) {
        const choices = page.locator(".practice-choice");
        await choices.first().waitFor();
        await page.mouse.move(1, 1);  // Hovering changes a button's colour.
        await page.waitForTimeout(250);
        const looks = await choices.evaluateAll((items) => items.map((item) => getComputedStyle(item).backgroundColor + getComputedStyle(item).borderColor));
        assert.equal(looks[0], looks[1], "Colour must not give the answer away");
        if (!step) await shoot(page, "practice");
        await choices.first().click();
        if ((await page.locator(".practice h2").innerText()).startsWith("Right!")) right += 1;
        await fits(page);
        await page.locator(".practice .primary").click();
      }
      await page.getByRole("heading", { name: `You got ${right} of 6 right.` }).waitFor();
      if (right < 6) { await page.getByRole("button", { name: "Try the ones I missed" }).click(); await page.getByText(`1 of ${6 - right}`).waitFor(); }
      await page.locator(".practice").getByRole("button", { name: "Close" }).click();
    }
    console.log("Practice: six balanced stories with an answer at once, for payers and shops");
    assert.deepEqual(errors, []);
  } finally {
    server.stdin.end("\n");
    await browser?.close();
    assert.equal((await ended)[0], 0);
  }
}
run().catch((error) => { console.error(error); process.exitCode = 1; });
