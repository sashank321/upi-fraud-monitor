import { useEffect, useMemo, useRef, useState } from "react";
import jsQR from "jsqr";
import qrcode from "qrcode-generator";

// Hindi and Telugu wording needs a check by native speakers before use outside the simulator.
const languages = {
  en: { name: "English", voice: "en-IN", listen: "Listen",
    match: "Safe. This code belongs to {shop}.",
    mismatch: "Stop! This code does not belong to {shop}. The money would go to {payee}. Do not pay.",
    unverified: "The money will go to {payee}. Ask the shopkeeper if this name is right.",
    suspicious: "Stop! Shops have reported this code. Do not pay {payee}.",
    unknown: "Stop! We do not know who owns this code. Do not pay.",
    shopMatch: "Good. This is your own code. The money comes to you.",
    shopMismatch: "Danger! This is not your code. The money goes to {payee}. Remove it now.",
    received: "{amount} rupees received.", tip: "Scanning a code always sends money. You never scan to receive money." },
  hi: { name: "हिन्दी", voice: "hi-IN", listen: "सुनिए",
    match: "सुरक्षित। यह कोड {shop} का है।",
    mismatch: "रुकिए! यह कोड {shop} का नहीं है। पैसा {payee} को जाएगा। पैसे मत भेजिए।",
    unverified: "यह पैसा {payee} को जाएगा। दुकानदार से पूछिए कि यह नाम सही है या नहीं।",
    suspicious: "रुकिए! दुकानों ने इस कोड की शिकायत की है। {payee} को पैसे मत भेजिए।",
    unknown: "रुकिए! पता नहीं यह कोड किसका है। पैसे मत भेजिए।",
    shopMatch: "ठीक है। यह आपका ही कोड है। पैसा आपको मिलेगा।",
    shopMismatch: "खतरा! यह आपका कोड नहीं है। पैसा {payee} को जा रहा है। इसे तुरंत हटाइए।",
    received: "{amount} रुपये मिले।", tip: "कोड स्कैन करने से पैसा जाता है, आता नहीं।" },
  te: { name: "తెలుగు", voice: "te-IN", listen: "వినండి",
    match: "సురక్షితం. ఈ కోడ్ {shop} ది.",
    mismatch: "ఆగండి! ఈ కోడ్ {shop} ది కాదు. డబ్బు {payee} కి వెళ్తుంది. చెల్లించకండి.",
    unverified: "ఈ డబ్బు {payee} కి వెళ్తుంది. ఈ పేరు సరైనదేనా అని దుకాణదారుని అడగండి.",
    suspicious: "ఆగండి! ఈ కోడ్ మీద దుకాణాలు ఫిర్యాదు చేశాయి. {payee} కి చెల్లించకండి.",
    unknown: "ఆగండి! ఈ కోడ్ ఎవరిదో తెలియదు. చెల్లించకండి.",
    shopMatch: "సరే. ఇది మీ కోడే. డబ్బు మీకే వస్తుంది.",
    shopMismatch: "ప్రమాదం! ఇది మీ కోడ్ కాదు. డబ్బు {payee} కి వెళ్తోంది. వెంటనే తీసివేయండి.",
    received: "{amount} రూపాయలు వచ్చాయి.", tip: "కోడ్ స్కాన్ చేస్తే డబ్బు వెళ్తుంది, రాదు." },
};
const languageKey = "upi-language";
const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key] ?? "");

function useLanguage() {
  const [language, setLanguage] = useState(() => {
    try { const saved = localStorage.getItem(languageKey); return languages[saved] ? saved : "en"; } catch { return "en"; }
  });
  return [language, (value) => { setLanguage(value); try { localStorage.setItem(languageKey, value); } catch { /* This visit still uses it. */ } }];
}

function speak(text, language) {
  const synth = window.speechSynthesis;
  if (!synth) return false;
  const voices = synth.getVoices();
  const voice = voices.find((item) => item.lang.replace("_", "-").toLowerCase().startsWith(language));
  // Some phones list voices late. A known list without this language means it would be read wrongly.
  if (voices.length && !voice) return false;
  const speech = new SpeechSynthesisUtterance(text);
  speech.lang = languages[language].voice;
  if (voice) speech.voice = voice;
  synth.cancel();
  synth.speak(speech);
  return true;
}

function LanguagePicker({ value, onChange }) {
  return <div className="qr-languages" role="group" aria-label="Language">{Object.entries(languages).map(([key, item]) =>
    <button type="button" key={key} lang={key} aria-pressed={value === key} onClick={() => onChange(key)}>{item.name}</button>)}</div>;
}

export function QrImage({ text, label }) {
  const { path, size } = useMemo(() => {
    const code = qrcode(0, "M");
    code.addData(text);
    code.make();
    const count = code.getModuleCount();
    let d = "";
    for (let row = 0; row < count; row += 1) for (let col = 0; col < count; col += 1) if (code.isDark(row, col)) d += `M${col + 4} ${row + 4}h1v1h-1z`;
    return { path: d, size: count + 8 };
  }, [text]);
  return <svg className="qr-image" role="img" aria-label={label} viewBox={`0 0 ${size} ${size}`} shapeRendering="crispEdges">
    <rect width={size} height={size} fill="#fff" /><path d={path} fill="#000" /></svg>;
}

function decode(source, width, height) {
  const scale = Math.min(1, 900 / Math.max(width, height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const context = canvas.getContext("2d", { willReadFrequently: true });
  context.drawImage(source, 0, 0, canvas.width, canvas.height);
  const image = context.getImageData(0, 0, canvas.width, canvas.height);
  return jsQR(image.data, image.width, image.height)?.data || null;
}

function Camera({ onRead, onFail }) {
  const video = useRef(null);
  const handlers = useRef({});
  handlers.current = { onRead, onFail };
  useEffect(() => {
    let stream;
    let timer;
    let stopped = false;
    async function start() {
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error("unavailable");
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
        if (stopped) return stream.getTracks().forEach((track) => track.stop());
        video.current.srcObject = stream;
        await video.current.play();
        timer = setInterval(() => {
          const view = video.current;
          if (!view?.videoWidth) return;
          const text = decode(view, view.videoWidth, view.videoHeight);
          if (text) { clearInterval(timer); handlers.current.onRead(text); }
        }, 250);
      } catch {
        if (!stopped) handlers.current.onFail();
      }
    }
    start();
    return () => { stopped = true; clearInterval(timer); stream?.getTracks().forEach((track) => track.stop()); };
  }, []);
  return <video ref={video} className="qr-camera" muted playsInline aria-label="Camera view. Point it at the QR code." />;
}

const demoLink = (address, name) => `upi://pay?pa=${address}&pn=${encodeURIComponent(name)}&cu=INR`;

/* Used by payers before paying and by shopkeepers to test the code on their own counter. */
export function QrCheck({ api, shopkeeper = false, shops = [], ownShop, demo, onPay, onDirect, onReport, onClose }) {
  const dialog = useRef(null);
  const heading = useRef(null);
  const busy = useRef(false);
  const [language, setLanguage] = useLanguage();
  const [shop, setShop] = useState(shopkeeper ? ownShop.id : "");
  const [camera, setCamera] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [mute, setMute] = useState(false);
  const words = languages[language];
  const chosen = shopkeeper ? ownShop : shops.find((item) => item.id === shop);
  useEffect(() => { dialog.current.showModal(); return () => window.speechSynthesis?.cancel(); }, []);
  const key = result && (shopkeeper ? (result.verdict === "match" ? "shopMatch" : "shopMismatch") : result.verdict);
  const message = result && fill(words[key], { shop: result.shop?.name, payee: result.payee?.name || result.address });
  useEffect(() => {
    if (!result) return;
    heading.current?.focus();
    setMute(!speak(message, language));
  }, [result, language]);
  async function check(text) {
    if (busy.current) return;
    busy.current = true;
    setCamera(false);
    setError("");
    try {
      setResult(await api(shopkeeper ? "/api/receiver/qr-check" : "/api/sender/qr-check",
        shopkeeper ? { qr: text } : { qr: text, shop: chosen ? chosen.id : null }));
    } catch (problem) {
      setError(problem.message);
    } finally {
      busy.current = false;
    }
  }
  async function readPhoto(event) {
    const [file] = event.target.files;
    event.target.value = "";
    if (!file) return;
    setError("");
    try {
      const image = await createImageBitmap(file);
      const text = decode(image, image.width, image.height);
      image.close();
      if (text) await check(text);
      else setError("No QR code found in this photo. Move closer and try again.");
    } catch {
      setError("This photo could not be opened.");
    }
  }
  const good = result?.verdict === "match";
  const ask = result?.verdict === "unverified";
  const ready = shopkeeper || shop;
  return <dialog ref={dialog} className="modal" aria-labelledby="qr-title" onClose={onClose}><div className="modal-box qr-box">
    <LanguagePicker value={language} onChange={setLanguage} />
    {result ? <div className={`qr-result ${good ? "qr-good" : ask ? "qr-ask" : "qr-bad"}`}>
      <span className="qr-symbol" aria-hidden="true">{good ? "✓" : ask ? "?" : "✕"}</span>
      <h2 id="qr-title" ref={heading} tabIndex={-1} lang={language}>{message}</h2>
      {result.payee && <p className="qr-name"><small>Real account name</small><strong>{result.payee.name}</strong><span>{result.address}</span></p>}
      {result.name_differs && <p className="qr-lie">The code itself says “{result.claimed_name}”. Anyone can print any name.</p>}
      <button type="button" className="quiet" lang={language} onClick={() => setMute(!speak(message, language))}>🔊 {words.listen}</button>
      {mute && <p className="muted">This phone has no {words.name} voice. Read the message above aloud.</p>}
      <div className="qr-actions">
        {!shopkeeper && good && <button type="button" className="primary" onClick={() => onPay(result)}>Continue to pay</button>}
        {!shopkeeper && ask && <><button type="button" className="primary" onClick={() => onPay(result)}>Yes, the shopkeeper confirmed this name</button>
          <button type="button" className="qr-stop" onClick={() => onReport(result.payee.id)}>No, the name is wrong</button></>}
        {!shopkeeper && result.verdict === "mismatch" && result.shop && <button type="button" className="primary" onClick={() => onDirect(result.shop.id)}>Pay {result.shop.name} directly</button>}
        {shopkeeper && !good && <ol className="qr-steps"><li>Remove or cover this code now.</li><li>Put up your own code from this page.</li>
          <li>Keep the fake code or a photo as evidence.</li><li>Call the cybercrime helpline 1930 or use cybercrime.gov.in.</li></ol>}
        <button type="button" className="quiet" onClick={() => setResult(null)}>Scan another code</button>
        <button type="button" className="quiet" onClick={() => dialog.current.close()}>{good || ask ? "Close" : "Close without paying"}</button>
      </div></div> : <>
      <h2 id="qr-title">{shopkeeper ? "Check the code on your counter" : "Check a shop’s QR code"}</h2>
      <p className="qr-tip" lang={language}>{words.tip}</p>
      {!shopkeeper && <fieldset className="qr-shops"><legend>Which shop are you at?</legend>
        {[...shops, { id: "none", name: "Another shop or person" }].map((item) => <label key={item.id}>
          <input type="radio" name="qr-shop" checked={shop === item.id} onChange={() => setShop(item.id)} /> {item.name}</label>)}</fieldset>}
      {ready && <>
        {camera ? <Camera onRead={check} onFail={() => { setCamera(false); setError("The camera is not available here. Take a photo of the code instead."); }} /> :
          <button type="button" className="primary full-width" onClick={() => { setError(""); setCamera(true); }}>Open camera</button>}
        <label className="qr-photo">Use a photo<input type="file" accept="image/*" capture="environment" onChange={readPhoto} /></label>
        <details><summary>Type or paste the code</summary><form onSubmit={(event) => { event.preventDefault(); check(typed); }}>
          <label htmlFor="qr-text">UPI link</label><input id="qr-text" value={typed} maxLength={1000} placeholder="upi://pay?pa=…" required onChange={(event) => setTyped(event.target.value)} />
          <button type="submit" className="quiet">Check code</button></form></details>
        {demo && chosen && <div className="demo-situation"><strong>Simulate a scan</strong>
          <button type="button" className="quiet" onClick={() => check(demoLink(`${chosen.id}@demo`, chosen.name))}>The shop’s own code</button>
          <button type="button" className="quiet" onClick={() => check(demoLink("new-recipient@demo", chosen.name))}>A scammer’s code pasted over it</button></div>}
      </>}
      {error && <p className="inline-notice notice-error" role="alert">{error}</p>}
      <button type="button" className="quiet" onClick={() => dialog.current.close()}>Close</button></>}
  </div></dialog>;
}

export function ShopCode({ api, shop, account, demo, payments, format }) {
  const [checking, setChecking] = useState(false);
  const [voice, setVoice] = useState(false);
  const [mute, setMute] = useState(false);
  const [language, setLanguage] = useLanguage();
  const seen = useRef(null);
  useEffect(() => {
    const credited = payments.filter((item) => item.status === "settled");
    const fresh = seen.current ? credited.filter((item) => !seen.current.has(item.id)) : [];
    seen.current = new Set(credited.map((item) => item.id));
    if (voice && fresh.length) {
      const total = fresh.reduce((sum, item) => sum + item.amount, 0) / 100;
      setMute(!speak(fill(languages[language].received, { amount: total }), language));
    }
  }, [payments]);
  return <section className="shop-code" aria-labelledby="shop-code-title"><h2 id="shop-code-title">My shop’s QR code</h2>
    {shop.alerts.length > 0 && <div className="qr-alert" role="alert"><strong>⚠ Someone else’s code was scanned at your shop</strong>
      {shop.alerts.map((alert) => <p key={alert.name}>Money would have gone to <b>{alert.name}</b>. Seen {alert.scans} {alert.scans === 1 ? "time" : "times"}.</p>)}
      <p>Check the code on your counter now.</p></div>}
    <QrImage text={demoLink(shop.address, shop.name)} label={`QR code for ${shop.name}`} />
    <button type="button" className="primary full-width" onClick={() => setChecking(true)}>Check the code on my counter</button>
    <p className="muted">{shop.last_clean_check ? `Last safe check ${format(shop.last_clean_check)}.` : "Not checked yet."} Check every morning and after leaving the counter.</p>
    <LanguagePicker value={language} onChange={setLanguage} />
    <button type="button" className="quiet" aria-pressed={voice} onClick={() => {
      const next = !voice;
      setVoice(next);
      if (next) setMute(!speak(fill(languages[language].received, { amount: 10 }), language));
    }}>{voice ? "🔊 Speaking payments aloud" : "🔈 Speak payments aloud"}</button>
    {mute && voice && <p className="muted">This device has no {languages[language].name} voice. Choose another language.</p>}
    <p className="muted">No sound after a customer pays? Do not trust their screen. Check that the money reached you.</p>
    {checking && <QrCheck api={api} shopkeeper ownShop={account} demo={demo} onClose={() => setChecking(false)} />}
  </section>;
}
