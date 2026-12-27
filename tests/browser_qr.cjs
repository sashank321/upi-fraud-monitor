// Optional local test of swapped shop codes. Needs Playwright, Chrome and a fresh web bundle.
// Set QR_CAMERA=1 with ffmpeg installed to also read the code through a simulated camera.
const { chromium } = require("playwright");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const server = spawn(process.env.PYTHON || "python", ["-u", "-c", `
from functools import partial
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from app import Handler
from autonomous_store import AutonomousStore
from demo_auth import DemoAuth
from operations import ledger_status
from orchestration import PaymentOrchestrator
with TemporaryDirectory() as folder:
    store = AutonomousStore(Path(folder) / "test.sqlite3")
    auth = DemoAuth(store, Path(folder) / "signins.json")
    handler = partial(Handler, store=store, auth=auth, model=None, public_url=None, openbot_url=None,
                      orchestrator=PaymentOrchestrator(store, None, SimpleNamespace(models={})))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        print(json.dumps([server.server_port, json.loads((Path(folder) / "signins.json").read_text())]))
        input()
        server.shutdown()
        assert ledger_status(store.path)["balanced"]
`], { cwd: path.join(__dirname, ".."), stdio: ["pipe", "pipe", "ignore"], windowsHide: true });

async function run() {
  const ended = once(server, "exit");
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "upi-qr-"));
  const errors = [];
  let browser;
  let camera;
  try {
    const [line] = await once(createInterface({ input: server.stdout }), "line");
    const [port, passwords] = JSON.parse(line);
    const origin = "http://127.0.0.1:" + port;
    async function open(owner, username) {
      const context = await owner.newContext({ viewport: { width: 390, height: 844 }, permissions: ["camera"] });
      const page = await context.newPage();
      page.on("pageerror", (error) => errors.push(error.message));
      page.setDefaultTimeout(9000);
      await page.addInitScript(() => {
        window.spoken = [];
        speechSynthesis.getVoices = () => [{ lang: "en-IN" }, { lang: "hi_IN" }];
        speechSynthesis.speak = (item) => window.spoken.push(item.text);
        window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
      });
      await page.goto(origin + "/login?account=" + username);
      await page.locator("#username").selectOption(username);
      await page.locator("#password").fill(passwords[username]);
      await page.locator(".access-form button").click();
      return page;
    }
    const fits = (page) => page.evaluate(() => [...document.querySelectorAll("dialog[open] .modal-box, html")].every((item) => item.scrollWidth <= item.clientWidth + 1));
    browser = await chromium.launch({ channel: "chrome", headless: true });
    const shop = await open(browser, "canteen");
    const genuine = path.join(folder, "genuine.png");
    // The counter code is the printed one. The code on the phone's own screen must not pass the counter check.
    await shop.emulateMedia({ media: "print" });
    await shop.locator(".print-sheet .qr-image").screenshot({ path: genuine });
    await shop.emulateMedia({ media: "screen" });
    await shop.getByRole("button", { name: /Show my code/ }).click();
    const onScreen = path.join(folder, "screen.png");
    await shop.locator(".shop-code > .qr-image").screenshot({ path: onScreen });
    // Draw the scammer's code with the same component, then use it as a sticker photo.
    const fake = path.join(folder, "fake.png");
    execFileSync(process.execPath, [path.join(__dirname, "..", "node_modules", "esbuild", "bin", "esbuild"), "--bundle", "--format=iife",
      "--global-name=maker", "--outfile=" + path.join(folder, "maker.js"), path.join(__dirname, "..", "node_modules", "qrcode-generator", "dist", "qrcode.mjs")], { stdio: "ignore" });
    const artist = await browser.newPage({ viewport: { width: 640, height: 480 } });
    await artist.setContent("<body style='margin:40px;background:#c9a27a'><div id=code></div></body>");
    await artist.addScriptTag({ path: path.join(folder, "maker.js") });
    await artist.evaluate(() => { const make = maker.default || maker.qrcode; const code = make(0, "M"); code.addData("upi://pay?pa=new-recipient@demo&pn=Campus%20Canteen&cu=INR"); code.make();
      document.querySelector("#code").innerHTML = code.createSvgTag(8, 32); document.querySelector("svg").style.transform = "rotate(9deg)"; });
    await artist.screenshot({ path: fake });

    const payer = await open(browser, "sender");
    await payer.getByRole("button", { name: /Scan a shop/ }).click();
    await payer.locator("dialog[open]").getByLabel("Campus Canteen").check();
    await payer.locator("dialog[open] input[type=file]").setInputFiles(fake);
    await payer.getByText(/Stop! This code does not belong to Campus Canteen/).waitFor();
    await payer.getByText(/The code says “Campus Canteen”/).waitFor();
    assert.equal(await payer.getByRole("button", { name: "Continue to pay" }).count(), 0);
    assert(await fits(payer));
    await payer.locator("dialog[open]").getByRole("button", { name: "हिन्दी" }).click();
    await payer.getByText(/रुकिए! यह कोड Campus Canteen का नहीं है/).waitFor();
    assert.match((await payer.evaluate(() => window.spoken)).at(-1), /^रुकिए/);
    await payer.locator("dialog[open]").getByRole("button", { name: "తెలుగు" }).click();
    await payer.getByText(/ఈ ఫోన్‌లో ఈ భాష వాయిస్ లేదు/).waitFor();
    assert(await fits(payer));
    if (process.env.QR_SHOTS) await payer.screenshot({ path: path.join(process.env.QR_SHOTS, "qr-stop.png") });
    await payer.locator("dialog[open]").getByRole("button", { name: "English" }).click();
    assert.equal(await payer.locator(".page-heading h1").innerText(), "Send money");
    console.log("Payer: a photo of the swapped code is stopped, spoken in Hindi, and explained when a voice is missing");
    await payer.getByRole("button", { name: "Pay Campus Canteen directly" }).click();
    assert(await payer.locator("input[name=payee][value=canteen]").isChecked());

    await payer.getByRole("button", { name: /Scan a shop/ }).click();
    await payer.locator("dialog[open]").getByLabel("Campus Canteen").check();
    await payer.locator("dialog[open] input[type=file]").setInputFiles(genuine);
    await payer.getByText("Safe. This code belongs to Campus Canteen.").waitFor();
    await payer.getByRole("button", { name: "Continue to pay" }).click();
    await payer.locator("#amount").fill("40");

    await shop.getByText(/A customer scanned a different code at your shop/).waitFor();
    assert(await fits(shop));
    if (process.env.QR_SHOTS) await shop.locator(".shop-code").screenshot({ path: path.join(process.env.QR_SHOTS, "qr-shop.png") });
    await shop.getByRole("button", { name: /Turn on voice/ }).click();
    await payer.getByRole("button", { name: /Review payment/ }).click();
    await payer.getByRole("slider").press("End");
    await payer.getByRole("slider").press("Enter");
    await payer.getByText("Payment sent", { exact: true }).waitFor();
    await shop.waitForFunction(() => window.spoken.includes("40 rupees received."));
    assert((await shop.evaluate(() => window.spoken)).some((text) => /A customer scanned a different code/.test(text)));
    await shop.getByRole("button", { name: "हिन्दी" }).click();
    await shop.getByRole("button", { name: /show an example of payments stopping/ }).click();
    await shop.waitForFunction(() => window.spoken.some((text) => /भुगतान आना बंद है/.test(text)));
    assert(await fits(shop));
    if (process.env.QR_SHOTS) await shop.locator(".shop-code").screenshot({ path: path.join(process.env.QR_SHOTS, "qr-shop.png") });
    const english = await shop.evaluate(() => [...document.querySelectorAll(".shop-code button, .shop-code p, .shop-code strong, .shop-code small, .shop-code h2")]
      .filter((item) => !item.closest(".print-sheet, .qr-languages, .demo-example") && /[A-Za-z]{3,}/.test(item.textContent)).map((item) => item.textContent));
    assert.deepEqual(english, [], "Untranslated text on the shop card");
    await shop.getByRole("button", { name: /Hide the example/ }).click();
    await shop.getByRole("button", { name: "English" }).click();
    console.log("Shop: the alert appears, the genuine code pays, and the credit is announced");

    await shop.getByRole("button", { name: /Check the code on my counter/ }).click();
    await shop.locator("dialog[open] input[type=file]").setInputFiles(fake);
    await shop.getByText(/Danger! This is not your code/).waitFor();
    await shop.getByText(/1930/).waitFor();
    await shop.getByRole("button", { name: "Scan another code" }).click();
    await shop.locator("dialog[open] input[type=file]").setInputFiles(onScreen);
    await shop.getByText(/That is the code on this phone/).waitFor();
    await shop.locator("dialog[open] input[type=file]").setInputFiles(genuine);
    await shop.getByText(/Good. This is your own code/).waitFor();
    await shop.getByRole("button", { name: "No, check another" }).click();
    await shop.locator("dialog[open]").getByRole("button", { name: "Close" }).click();
    await shop.getByText(/Danger! Another person's code is at your shop/).waitFor();
    await shop.getByRole("button", { name: /Check the code on my counter/ }).click();
    await shop.locator("dialog[open] input[type=file]").setInputFiles(genuine);
    await shop.getByRole("button", { name: "Yes, all of them" }).click();
    await shop.getByText(/Counter code checked today/).waitFor();
    assert.equal(await shop.locator(".qr-alert").count(), 0);

    await payer.getByRole("button", { name: "New payment" }).click();
    await payer.getByRole("button", { name: /Scan a shop/ }).click();
    await payer.locator("dialog[open]").getByLabel("Another shop or person").check();
    await payer.locator("dialog[open] input[type=file]").setInputFiles(fake);
    await payer.getByText(/Ask the shopkeeper if this name is right/).waitFor();  // One shop alone cannot accuse an account.
    await payer.getByRole("button", { name: "Scan another code" }).click();
    await payer.getByText("Type the code").click();
    await payer.locator("#qr-text").fill("upi://collect?pa=new-recipient@demo&am=5000");
    await payer.locator(".qr-submit").click();
    await payer.getByText(/Do not approve it/).waitFor();
    console.log("Shop check, on-screen code, alert closing and a money-request code passed");

    if (process.env.QR_CAMERA) {
      const video = path.join(folder, "camera.mjpeg");
      execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-loop", "1", "-i", fake, "-t", "2", "-r", "10", "-pix_fmt", "yuvj420p", video]);
      camera = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream", "--use-file-for-fake-video-capture=" + video] });
      const live = await open(camera, "sender");
      await live.getByRole("button", { name: /Scan a shop/ }).click();
      await live.locator("dialog[open]").getByLabel("Campus Canteen").check();
      await live.getByRole("button", { name: "Open camera" }).click();
      await live.getByText(/Stop! This code does not belong/).waitFor({ timeout: 15000 });
      assert.equal(await live.locator("video").count(), 0);
      console.log("Camera: the swapped code is stopped from live video");
    }
    assert.deepEqual(errors, []);
  } finally {
    server.stdin.end("\n");
    await browser?.close();
    await camera?.close();
    fs.rmSync(folder, { recursive: true, force: true });
    assert.equal((await ended)[0], 0);
  }
}
run().catch((error) => { console.error(error); process.exitCode = 1; });
