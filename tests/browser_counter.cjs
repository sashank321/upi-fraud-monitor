// Optional local test of the offline counter check. Needs Playwright and Chrome. Run npm run build:counter first.
// Set QR_CAMERA=1 with ffmpeg installed to include simulated camera video.
const { chromium } = require("playwright");
const { execFileSync } = require("node:child_process");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");

const root = path.join(__dirname, "..");
const dist = path.join(root, "counter", "dist");
const types = { html: "text/html", js: "text/javascript", css: "text/css", svg: "image/svg+xml", webmanifest: "application/manifest+json" };
const genuine = "upi://pay?pa=Q000000001@ybl&pn=PhonePeMerchant&mc=0000&mode=02&purpose=00";
const second = "upi://pay?pa=paytmqr0000000001@paytm&pn=Paytm%20Merchant";
const fake = "upi://pay?pa=thief@okbank&pn=PhonePeMerchant";

async function run() {
  const requests = [];
  const errors = [];
  const server = http.createServer((request, response) => {
    requests.push(request.url);
    const name = request.url === "/" ? "index.html" : request.url.slice(1).split("?")[0];
    if (!/^[\w.-]+$/.test(name) || !fs.existsSync(path.join(dist, name))) return response.writeHead(404).end();
    response.writeHead(200, { "Content-Type": types[name.split(".").pop()] || "text/plain" }).end(fs.readFileSync(path.join(dist, name)));
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  const origin = `http://127.0.0.1:${server.address().port}/`;
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "counter-"));
  const browsers = [];
  try {
    const browser = await chromium.launch({ channel: "chrome", headless: true });
    browsers.push(browser);
    const entry = path.join(folder, "lab.js");
    fs.writeFileSync(entry, `import qr from ${JSON.stringify(path.join(root, "node_modules/qrcode-generator/dist/qrcode.mjs"))};
      import { findCodes } from ${JSON.stringify(path.join(root, "counter/scan.mjs"))}; window.lab = { qr, findCodes };`);
    execFileSync(process.execPath, [path.join(root, "node_modules/esbuild/bin/esbuild"), entry, "--bundle", "--format=iife", "--outfile=" + path.join(folder, "lab.out.js")], { stdio: "ignore" });
    const lab = await browser.newPage();
    await lab.goto("about:blank");
    await lab.addScriptTag({ path: path.join(folder, "lab.out.js") });
    await lab.evaluate(() => {
      window.poster = (text, size = 420) => {
        const code = window.lab.qr(0, "M"); code.addData(text); code.make();
        const canvas = Object.assign(document.createElement("canvas"), { width: size, height: size });
        const context = canvas.getContext("2d"); const count = code.getModuleCount(); const unit = size / (count + 8);
        context.fillStyle = "#fff"; context.fillRect(0, 0, size, size); context.fillStyle = "#111";
        for (let y = 0; y < count; y += 1) for (let x = 0; x < count; x += 1) if (code.isDark(y, x)) context.fillRect((x + 4) * unit, (y + 4) * unit, unit + .5, unit + .5);
        return canvas;
      };
      window.scene = (items, { width = 1280, height = 960, after } = {}) => {
        const canvas = Object.assign(document.createElement("canvas"), { width, height }); const context = canvas.getContext("2d");
        context.fillStyle = "#a98260"; context.fillRect(0, 0, width, height);
        for (const { text, x = width / 2, y = height / 2, size = 420, turn = 0, squash = 1, skew = 0, filter = "none" } of items) {
          context.save(); context.translate(x, y); context.rotate(turn * Math.PI / 180); context.transform(squash, skew, 0, 1, 0, 0); context.filter = filter;
          context.drawImage(window.poster(text), -size / 2, -size / 2, size, size); context.restore();
        }
        after?.(context, width, height); return canvas;
      };
    });
    const conditions = await lab.evaluate(async (text) => {
      const middle = (context, width, height, draw) => { context.save(); context.translate(width / 2, height / 2); draw(context); context.restore(); };
      const cases = {
        "clean": [{}], "turned 35 degrees": [{ turn: 35 }], "upside down": [{ turn: 180 }], "seen from the side": [{ squash: .62, skew: .18 }],
        "far away": [{ size: 150 }], "very far away": [{ size: 90 }], "slightly blurred": [{ filter: "blur(2.5px)" }], "badly blurred": [{ filter: "blur(7px)" }],
        "code darker than the counter": [{ filter: "brightness(.3)" }],
        "dark room": [{}, (c, w, h) => { const image = c.getImageData(0, 0, w, h); let seed = 7;
          for (let at = 0; at < image.data.length; at += 4) { seed = (seed * 16807) % 2147483647; const grain = (seed / 2147483647 - .5) * 14; for (let part = 0; part < 3; part += 1) image.data[at + part] = image.data[at + part] * .14 + 6 + grain; } c.putImageData(image, 0, 0); }], "faded print": [{ filter: "contrast(.25)" }],
        "small shine": [{}, (c, w, h) => middle(c, w, h, () => { const g = c.createRadialGradient(40, 50, 5, 40, 50, 55); g.addColorStop(0, "#fff"); g.addColorStop(1, "#fff0"); c.fillStyle = g; c.fillRect(-60, -60, 220, 220); })],
        "large shine": [{}, (c, w, h) => middle(c, w, h, () => { const g = c.createRadialGradient(30, 30, 40, 30, 30, 170); g.addColorStop(0, "#fff"); g.addColorStop(1, "#fff0"); c.fillStyle = g; c.fillRect(-220, -220, 460, 460); })],
        "half in shadow": [{}, (c, w, h) => { c.fillStyle = "#000a"; c.fillRect(0, 0, w / 2, h); }],
        "corner torn off": [{}, (c, w, h) => middle(c, w, h, () => { c.fillStyle = "#a98260"; c.beginPath(); c.moveTo(210, 210); c.lineTo(95, 210); c.lineTo(210, 95); c.fill(); })],
        "marker corner torn off": [{}, (c, w, h) => middle(c, w, h, () => { c.fillStyle = "#a98260"; c.fillRect(-210, -210, 150, 150); })],
        "logo in the middle": [{}, (c, w, h) => middle(c, w, h, () => { c.fillStyle = "#fff"; c.fillRect(-38, -38, 76, 76); })],
      };
      const read = {};
      for (const [name, [item, after]] of Object.entries(cases)) {
        const canvas = window.scene([{ text, ...item }], { after }); const found = await window.lab.findCodes(canvas, canvas.width, canvas.height);
        read[name] = found.length === 0 ? "not read" : found.every((value) => value === text) ? "read" : "WRONG";
      }
      return read;
    }, genuine);
    console.log("Photo conditions:", JSON.stringify(conditions, null, 1));
    assert(!Object.values(conditions).includes("WRONG"), "A damaged code must never be read as another account");
    for (const name of ["clean", "turned 35 degrees", "upside down", "seen from the side", "slightly blurred", "half in shadow", "corner torn off", "dark room", "code darker than the counter", "large shine"]) assert.equal(conditions[name], "read", name);

    const pairs = await lab.evaluate(async ([good, bad]) => {
      const layouts = { "side by side": [{ x: 340 }, { x: 930 }], "touching": [{ x: 430 }, { x: 850 }], "one above the other": [{ y: 250, size: 380 }, { y: 710, size: 380 }],
        "small fake beside": [{ x: 430 }, { x: 980, size: 200, turn: 12 }], "both tilted": [{ x: 330, turn: 14 }, { x: 930, turn: -11 }], "corner to corner": [{ x: 300, y: 260, size: 340 }, { x: 960, y: 690, size: 340 }] };
      const read = {};
      for (const [name, [first, other]] of Object.entries(layouts)) for (const swap of [false, true]) {
        const canvas = window.scene([{ text: swap ? bad : good, ...first }, { text: swap ? good : bad, ...other }]);
        const started = performance.now(); const found = await window.lab.findCodes(canvas, canvas.width, canvas.height);
        read[name + (swap ? " (swapped)" : "")] = [found.includes(bad), found.includes(good), Math.round(performance.now() - started)];
      }
      return read;
    }, [genuine, fake]);
    console.log("Two codes in view [fake seen, genuine seen, ms]:", JSON.stringify(pairs));
    for (const [name, [fakeSeen]] of Object.entries(pairs)) assert(fakeSeen, "Missed the fake code: " + name);

    const picture = async (name, items) => {
      const url = await lab.evaluate((list) => window.scene(list).toDataURL("image/png"), items);
      const file = path.join(folder, name + ".png"); fs.writeFileSync(file, Buffer.from(url.split(",")[1], "base64")); return file;
    };
    const files = { mine: await picture("mine", [{ text: genuine }]), other: await picture("other", [{ text: second }]), fake: await picture("fake", [{ text: fake, turn: 8 }]),
      pair: await picture("pair", [{ text: genuine, x: 340 }, { text: fake, x: 930 }]), nothing: await picture("nothing", []), web: await picture("web", [{ text: "https://pay.example/win" }]) };

    async function open(owner, options = {}) {
      const context = await owner.newContext({ viewport: { width: 360, height: 740 }, locale: "en-IN", ...options });
      const page = await context.newPage();
      page.setDefaultTimeout(9000);
      page.on("pageerror", (error) => errors.push(error.message));
      page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
      await page.addInitScript(() => { window.spoken = []; if (!window.speechSynthesis) return;
        speechSynthesis.getVoices = () => [{ lang: "en-IN" }, { lang: "hi-IN" }]; speechSynthesis.speak = (item) => window.spoken.push(item.text);
        window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } }; });
      await page.goto(origin);
      return { context, page };
    }
    const fits = async (page) => assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "The page must not scroll sideways");
    const shoot = (page, file) => { fs.utimesSync(files[file], new Date(), new Date()); return page.locator("input[type=file]").setInputFiles(files[file]); };
    const { context, page } = await open(browser);
    await page.getByRole("button", { name: "Save my genuine code" }).click();
    await page.getByText(/Do not scan the sticker on your counter now/).waitFor();
    assert.match((await page.evaluate(() => window.spoken)).at(-1), /Do not scan the sticker/);
    await page.getByRole("button", { name: "I am ready" }).click();
    await page.getByText(/The camera cannot open/).waitFor();
    fs.utimesSync(files.mine, new Date(Date.now() - 86400000), new Date(Date.now() - 86400000));
    await page.locator("input[type=file]").setInputFiles(files.mine);
    await page.getByText(/This is an old photo/).waitFor();
    await shoot(page, "pair");
    await page.getByText(/not a payment code we can read/).waitFor();  // Never guess which of two codes is genuine.
    await page.getByRole("button", { name: "I am ready" }).click();
    await shoot(page, "mine");
    await page.getByText("q000000001@ybl").waitFor();
    await page.getByRole("button", { name: /Yes, this is mine/ }).click();
    await page.getByText(/pay you ₹1/).waitFor();
    await page.getByRole("button", { name: "OK" }).click();
    await page.getByText("Not checked today").waitFor();
    console.log("Setup: warns about the counter sticker, refuses an old photo and two codes, then saves");

    async function check(file) { await page.getByRole("button", { name: /Check my counter|check another|Scan again/ }).first().click(); await shoot(page, file); }
    await check("nothing");
    await page.getByText(/No code found/).waitFor();
    await shoot(page, "mine");
    await page.getByText("Good. This is your code.").waitFor();
    await page.getByText("Is there any other code on your counter?").waitFor();
    await check("pair");
    await page.getByText(/Danger! This is not your code/).waitFor();
    await page.getByText("thief@okbank").waitFor();
    assert.equal(await page.locator("a[href='tel:1930']").count(), 1);
    await fits(page);
    if (process.env.QR_SHOTS) await page.screenshot({ path: path.join(process.env.QR_SHOTS, "counter-bad.png"), fullPage: true });
    await check("web");
    await page.getByText(/opens a website/).waitFor();
    await page.getByRole("button", { name: /Back/ }).click();
    await page.getByText("A wrong code was found today").waitFor();
    await check("other");
    await page.getByText(/Danger! This is not your code/).waitFor();  // A genuine code that was never saved is not trusted.
    await check("mine");
    await page.getByRole("button", { name: "No, I checked all" }).click();
    await page.getByText("Checked today").waitFor();
    console.log("Check: a fake beside the genuine code is caught, and a website or unsaved code is refused");

    for (const [name, title, state] of [["हिन्दी", "काउंटर जाँच", "आज जाँच हो गई"], ["తెలుగు", "కౌంటర్ తనిఖీ", "ఈరోజు తనిఖీ అయింది"]]) {
      await page.getByRole("button", { name }).click();
      await page.getByRole("heading", { name: title }).waitFor();
      await page.getByText(state, { exact: true }).first().waitFor();
      const english = await page.evaluate(() => [...document.querySelectorAll("section *")].filter((item) => !item.children.length && /[A-Za-z]{3,}/.test(item.textContent)).map((item) => item.textContent));
      assert.deepEqual(english, [], name);
      await fits(page);
      if (process.env.QR_SHOTS) await page.screenshot({ path: path.join(process.env.QR_SHOTS, `counter-${title === "काउंटर जाँच" ? "hi" : "te"}.png`), fullPage: true });
    }
    await check2(page, "fake");
    await page.getByText(/ఈ ఫోన్‌లో ఈ భాష వాయిస్ లేదు/).waitFor();
    // Hoisted helper for the Telugu screen.
    async function check2(view, file) { await view.getByRole("button", { name: /నా కౌంటర్ తనిఖీ/ }).click(); await shoot(view, file); }

    // Offline: stop the server, reload, and check again.
    await page.evaluate(() => navigator.serviceWorker.ready);
    await context.setOffline(true);
    await page.reload();
    await page.getByRole("button", { name: "English" }).click();
    await check("mine");
    await page.getByText("Good. This is your code.").waitFor();
    await page.getByRole("button", { name: "No, I checked all" }).click();
    // Next morning the same open page must ask again.
    await page.evaluate(() => { const real = Date.now; Date.now = () => real() + 86400000; document.dispatchEvent(new Event("visibilitychange")); });
    await page.getByText("Not checked today").waitFor();
    await context.setOffline(false);
    assert(requests.every((url) => /^\/([\w.-]+)?$/.test(url)), "Only the app's own files may be requested: " + requests);
    console.log("Offline check works, the next day asks again, and no shop data left the page");

    const blocked = await browser.newContext({ viewport: { width: 360, height: 740 }, locale: "en-IN" });
    const locked = await blocked.newPage(); locked.setDefaultTimeout(9000);
    await locked.addInitScript(() => Object.defineProperty(window, "localStorage", { get() { throw new DOMException("blocked", "SecurityError"); } }));
    await locked.goto(origin);
    await locked.getByRole("button", { name: "Save my genuine code" }).click();
    await locked.getByText("Type my UPI ID instead").click();
    await locked.locator("#upi-id").fill("not complete"); await locked.getByRole("button", { name: "OK" }).click();
    await locked.getByText(/not complete/).first().waitFor();
    await locked.locator("#upi-id").fill("Lakshmi@OkBank"); await locked.getByRole("button", { name: "OK" }).click();
    await locked.getByText("lakshmi@okbank").waitFor(); await locked.getByRole("button", { name: /Yes, this is mine/ }).click();
    await locked.getByText(/could not save/).waitFor();
    console.log("Blocked storage and a mistyped ID are explained");

    if (process.env.QR_CAMERA) for (const [file, expected] of [["pair", /Danger! This is not your code/], ["mine", /Good. This is your code/]]) {
      const video = path.join(folder, file + ".mjpeg");
      execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-loop", "1", "-i", files[file], "-t", "2", "-r", "10", "-pix_fmt", "yuvj420p", video]);
      const live = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--use-file-for-fake-video-capture=" + video] });
      browsers.push(live);
      const { page: view } = await open(live, { permissions: ["camera"] });
      await view.evaluate(() => localStorage.setItem("counter-check-v1", JSON.stringify({ codes: [{ address: "q000000001@ybl", name: "", savedAt: 1 }], checks: [], language: "en" })));
      await view.reload();
      await view.getByRole("button", { name: /Check my counter/ }).click();
      await view.getByText(expected).waitFor({ timeout: 20000 });
      assert.equal(await view.locator("video").count(), 0);
      console.log("Camera video passed:", file);
    }
    assert.deepEqual(errors.filter((text) => !/ERR_INTERNET_DISCONNECTED/.test(text)), []);
  } finally {
    for (const browser of browsers) await browser.close();
    server.close();
    fs.rmSync(folder, { recursive: true, force: true });
  }
}
run().catch((error) => { console.error(error); process.exitCode = 1; });
