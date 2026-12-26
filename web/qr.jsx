import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import jsQR from "jsqr";
import qrcode from "qrcode-generator";

// Hindi and Telugu wording needs a check by native speakers before use outside the simulator.
const languages = {
  en: { name: "English", voice: "en-IN", listen: "Listen",
    title: "My shop", today: "Received today", last: "Last payment", none: "No payment yet today", check: "Check the code on my counter", morning: "Please check your counter code today.", done: "Counter code checked today", urgent: "Danger! Another person's code is at your shop. Money is going to {payee}. Check your counter now.", notice: "A customer scanned a different code at your shop. Please check your counter.", quiet: "Payments have stopped. You received {received} in the last {hours} hours. Usually you get {usual}. If your shop is open, check your code now.", closed: "My shop is closed today", closedNote: "Shop closed today. The quiet warning is off until tomorrow.", voiceOn: "Voice is on", voiceOff: "Turn on voice", offline: "No internet. We cannot tell you about payments now.", show: "Show my code", hide: "Hide my code", print: "Print my code", trust: "No sound? The money has not come. Do not trust the customer's screen.", all: "Did you check every code on your counter?", yes: "Yes, all of them", no: "No, check another", s1: "Remove or cover this code now.", s2: "Put up your own code.", s3: "Keep the fake code or take a photo.", s4: "Call 1930 for help.", again: "Scan another code", close: "Close", camera: "Open camera", photo: "Use a photo", type: "Type the code", noVoice: "This phone has no voice for this language. Ask someone to read this.", accountName: "Real account name", lie: "The code says “{name}”. Anyone can print any name.", which: "Which shop are you at?", other: "Another shop or person", cont: "Continue to pay", confirmed: "Yes, the shopkeeper confirmed this name", wrong: "No, the name is wrong", direct: "Pay {shop} directly", stop: "Close without paying", failed: "This code cannot be used. Try again.", noCamera: "The camera is not available. Use a photo.", checkShop: "Check a shop's code",
    match: "Safe. This code belongs to {shop}.",
    mismatch: "Stop! This code does not belong to {shop}. The money would go to {payee}. Do not pay.",
    unverified: "The money will go to {payee}. Ask the shopkeeper if this name is right.",
    suspicious: "Stop! Shops have reported this code. Do not pay {payee}.",
    unknown: "Stop! We do not know who owns this code. Do not pay.",
    shopMatch: "Good. This is your own code. The money comes to you.",
    shopMismatch: "Danger! This is not your code. The money goes to {payee}. Remove it now.",
    received: "{amount} rupees received.", tip: "Scanning a code always sends money. You never scan to receive money." },
  hi: { name: "हिन्दी", voice: "hi-IN", listen: "सुनिए",
    title: "मेरी दुकान", today: "आज मिला", last: "पिछला भुगतान", none: "आज अभी कोई भुगतान नहीं", check: "काउंटर का कोड जाँचें", morning: "आज अपने काउंटर का कोड जाँच लीजिए।", done: "आज काउंटर का कोड जाँचा गया", urgent: "खतरा! आपकी दुकान पर किसी और का कोड लगा है। पैसा {payee} को जा रहा है। अभी अपना काउंटर देखिए।", notice: "एक ग्राहक ने आपकी दुकान पर दूसरा कोड स्कैन किया। अपना काउंटर देख लीजिए।", quiet: "भुगतान आना बंद है। पिछले {hours} घंटों में {received} भुगतान आए। आम तौर पर {usual} आते हैं। दुकान खुली है तो अभी अपना कोड जाँचिए।", closed: "आज मेरी दुकान बंद है", closedNote: "आज दुकान बंद है। यह चेतावनी कल तक बंद रहेगी।", voiceOn: "आवाज़ चालू है", voiceOff: "आवाज़ चालू करें", offline: "इंटरनेट नहीं है। अभी भुगतान की जानकारी नहीं मिल सकती।", show: "मेरा कोड दिखाएँ", hide: "मेरा कोड छिपाएँ", print: "मेरा कोड छापें", trust: "आवाज़ नहीं आई? तो पैसा नहीं आया। ग्राहक की स्क्रीन पर भरोसा मत कीजिए।", all: "क्या आपने काउंटर के सभी कोड जाँच लिए?", yes: "हाँ, सभी", no: "नहीं, एक और जाँचें", s1: "इस कोड को अभी हटाइए या ढक दीजिए।", s2: "अपना कोड लगाइए।", s3: "नकली कोड रखिए या उसकी फ़ोटो लीजिए।", s4: "मदद के लिए 1930 पर फ़ोन कीजिए।", again: "दूसरा कोड स्कैन करें", close: "बंद करें", camera: "कैमरा खोलें", photo: "फ़ोटो चुनें", type: "कोड लिखें", noVoice: "इस फ़ोन में इस भाषा की आवाज़ नहीं है। किसी से पढ़वा लीजिए।", accountName: "खाते का असली नाम", lie: "कोड पर “{name}” लिखा है। कोई भी कोई भी नाम छाप सकता है।", which: "आप किस दुकान पर हैं?", other: "दूसरी दुकान या व्यक्ति", cont: "भुगतान करें", confirmed: "हाँ, दुकानदार ने कहा नाम सही है", wrong: "नहीं, नाम गलत है", direct: "सीधे {shop} को भुगतान करें", stop: "बिना भुगतान बंद करें", failed: "यह कोड काम नहीं करेगा। फिर कोशिश कीजिए।", noCamera: "कैमरा नहीं चल रहा। फ़ोटो चुनिए।", checkShop: "दुकान का कोड जाँचें",
    match: "सुरक्षित। यह कोड {shop} का है।",
    mismatch: "रुकिए! यह कोड {shop} का नहीं है। पैसा {payee} को जाएगा। पैसे मत भेजिए।",
    unverified: "यह पैसा {payee} को जाएगा। दुकानदार से पूछिए कि यह नाम सही है या नहीं।",
    suspicious: "रुकिए! दुकानों ने इस कोड की शिकायत की है। {payee} को पैसे मत भेजिए।",
    unknown: "रुकिए! पता नहीं यह कोड किसका है। पैसे मत भेजिए।",
    shopMatch: "ठीक है। यह आपका ही कोड है। पैसा आपको मिलेगा।",
    shopMismatch: "खतरा! यह आपका कोड नहीं है। पैसा {payee} को जा रहा है। इसे तुरंत हटाइए।",
    received: "{amount} रुपये मिले।", tip: "कोड स्कैन करने से पैसा जाता है, आता नहीं।" },
  te: { name: "తెలుగు", voice: "te-IN", listen: "వినండి",
    title: "నా దుకాణం", today: "ఈరోజు వచ్చింది", last: "చివరి చెల్లింపు", none: "ఈరోజు ఇంకా చెల్లింపు రాలేదు", check: "కౌంటర్ కోడ్ తనిఖీ చేయండి", morning: "ఈరోజు మీ కౌంటర్ కోడ్ తనిఖీ చేయండి.", done: "ఈరోజు కౌంటర్ కోడ్ తనిఖీ అయింది", urgent: "ప్రమాదం! మీ దుకాణంలో వేరొకరి కోడ్ ఉంది. డబ్బు {payee} కి వెళ్తోంది. ఇప్పుడే కౌంటర్ చూడండి.", notice: "ఒక కస్టమర్ మీ దుకాణంలో వేరే కోడ్ స్కాన్ చేశారు. మీ కౌంటర్ చూడండి.", quiet: "చెల్లింపులు ఆగిపోయాయి. గత {hours} గంటల్లో {received} వచ్చాయి. మామూలుగా {usual} వస్తాయి. దుకాణం తెరిచి ఉంటే ఇప్పుడే కోడ్ తనిఖీ చేయండి.", closed: "ఈరోజు నా దుకాణం మూసి ఉంది", closedNote: "ఈరోజు దుకాణం మూసి ఉంది. ఈ హెచ్చరిక రేపటి వరకు ఉండదు.", voiceOn: "వాయిస్ ఆన్‌లో ఉంది", voiceOff: "వాయిస్ ఆన్ చేయండి", offline: "ఇంటర్నెట్ లేదు. ఇప్పుడు చెల్లింపుల గురించి చెప్పలేము.", show: "నా కోడ్ చూపించు", hide: "నా కోడ్ దాచు", print: "నా కోడ్ ప్రింట్ చేయండి", trust: "శబ్దం రాలేదా? అయితే డబ్బు రాలేదు. కస్టమర్ స్క్రీన్ నమ్మకండి.", all: "కౌంటర్ మీద ఉన్న అన్ని కోడ్‌లు తనిఖీ చేశారా?", yes: "అవును, అన్నీ", no: "లేదు, ఇంకొకటి చూడాలి", s1: "ఈ కోడ్‌ను ఇప్పుడే తీసేయండి లేదా కప్పండి.", s2: "మీ సొంత కోడ్ పెట్టండి.", s3: "నకిలీ కోడ్ దాచండి లేదా ఫోటో తీయండి.", s4: "సహాయం కోసం 1930 కి ఫోన్ చేయండి.", again: "ఇంకో కోడ్ స్కాన్ చేయండి", close: "మూసివేయండి", camera: "కెమెరా తెరవండి", photo: "ఫోటో వాడండి", type: "కోడ్ టైప్ చేయండి", noVoice: "ఈ ఫోన్‌లో ఈ భాష వాయిస్ లేదు. ఎవరినైనా చదవమని అడగండి.", accountName: "ఖాతా అసలు పేరు", lie: "కోడ్ మీద “{name}” అని ఉంది. ఎవరైనా ఏ పేరైనా ముద్రించవచ్చు.", which: "మీరు ఏ దుకాణంలో ఉన్నారు?", other: "వేరే దుకాణం లేదా వ్యక్తి", cont: "చెల్లించండి", confirmed: "అవును, దుకాణదారు ఈ పేరు సరైనదన్నారు", wrong: "కాదు, పేరు తప్పు", direct: "నేరుగా {shop} కి చెల్లించండి", stop: "చెల్లించకుండా మూసివేయండి", failed: "ఈ కోడ్ పనిచేయదు. మళ్లీ ప్రయత్నించండి.", noCamera: "కెమెరా పనిచేయడం లేదు. ఫోటో వాడండి.", checkShop: "దుకాణం కోడ్ తనిఖీ చేయండి",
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

function speak(text, language, { queue = false } = {}) {
  const synth = window.speechSynthesis;
  if (!synth) return false;
  const voices = synth.getVoices();
  const voice = voices.find((item) => item.lang.replace("_", "-").toLowerCase().startsWith(language));
  // Some phones list voices late. A known list without this language means it would be read wrongly.
  if (voices.length && !voice) return false;
  const speech = new SpeechSynthesisUtterance(text);
  speech.lang = languages[language].voice;
  if (voice) speech.voice = voice;
  if (!queue) synth.cancel();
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

const demoLink = (address, name, note = "") => `upi://pay?pa=${address}&pn=${encodeURIComponent(name)}&cu=INR${note && `&tn=${note}`}`;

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
  async function confirmAll() {
    try { await api("/api/receiver/qr-confirm", { scan: result.scan }); dialog.current.close(); }
    catch (problem) { setResult(null); setError(problem.message); }
  }
  const steps = [words.s1, words.s2, words.s3, words.s4];
  return <dialog ref={dialog} className="modal" aria-labelledby="qr-title" onClose={onClose}><div className="modal-box qr-box" lang={language}>
    <LanguagePicker value={language} onChange={setLanguage} />
    {result ? <div className={`qr-result ${good ? "qr-good" : ask ? "qr-ask" : "qr-bad"}`}>
      <span className="qr-symbol" aria-hidden="true">{good ? "✓" : ask ? "?" : "✕"}</span>
      <h2 id="qr-title" ref={heading} tabIndex={-1}>{message}</h2>
      {result.payee && <p className="qr-name"><small>{words.accountName}</small><strong>{result.payee.name}</strong><span>{result.address}</span></p>}
      {result.name_differs && <p className="qr-lie">{fill(words.lie, { name: result.claimed_name })}</p>}
      <button type="button" className="quiet" onClick={() => setMute(!speak(shopkeeper && !good ? [message, ...steps].join(" ") : message, language))}>🔊 {words.listen}</button>
      {mute && <p className="muted">{words.noVoice}</p>}
      <div className="qr-actions">
        {!shopkeeper && good && <button type="button" className="primary" onClick={() => onPay(result)}>{words.cont}</button>}
        {!shopkeeper && ask && <><button type="button" className="primary" onClick={() => onPay(result)}>{words.confirmed}</button>
          <button type="button" className="qr-stop" onClick={() => onReport(result.payee.id)}>{words.wrong}</button></>}
        {!shopkeeper && result.verdict === "mismatch" && result.shop && <button type="button" className="primary" onClick={() => onDirect(result.shop.id)}>{fill(words.direct, { shop: result.shop.name })}</button>}
        {shopkeeper && !good && <ol className="qr-steps">{steps.map((step) => <li key={step}>{step}</li>)}</ol>}
        {shopkeeper && good ? <><strong>{words.all}</strong>
          <button type="button" className="primary" onClick={confirmAll}>{words.yes}</button>
          <button type="button" className="quiet" onClick={() => setResult(null)}>{words.no}</button></> : <>
          <button type="button" className="quiet" onClick={() => setResult(null)}>{words.again}</button>
          <button type="button" className="quiet" onClick={() => dialog.current.close()}>{good || ask || shopkeeper ? words.close : words.stop}</button></>}
      </div></div> : <>
      <h2 id="qr-title">{shopkeeper ? words.check : words.checkShop}</h2>
      {!shopkeeper && <p className="qr-tip">{words.tip}</p>}
      {!shopkeeper && <fieldset className="qr-shops"><legend>{words.which}</legend>
        {[...shops, { id: "none", name: words.other }].map((item) => <label key={item.id}>
          <input type="radio" name="qr-shop" value={item.id} checked={shop === item.id} onChange={() => setShop(item.id)} /> {item.name}</label>)}</fieldset>}
      {ready && <>
        {camera ? <Camera onRead={check} onFail={() => { setCamera(false); setError(words.noCamera); }} /> :
          <button type="button" className="primary full-width" onClick={() => { setError(""); setCamera(true); }}>📷 {words.camera}</button>}
        <label className="qr-photo">🖼 {words.photo}<input type="file" accept="image/*" capture="environment" onChange={readPhoto} /></label>
        <details><summary>{words.type}</summary><form onSubmit={(event) => { event.preventDefault(); check(typed); }}>
          <label htmlFor="qr-text">UPI</label><input id="qr-text" value={typed} maxLength={1000} placeholder="upi://pay?pa=…" required onChange={(event) => setTyped(event.target.value)} />
          <button type="submit" className="quiet qr-submit">{shopkeeper ? words.check : words.checkShop}</button></form></details>
        {demo && chosen && <div className="demo-situation"><strong>Simulate a scan</strong>
          <button type="button" className="quiet" onClick={() => check(demoLink(`${chosen.id}@demo`, chosen.name))}>The shop’s own code</button>
          <button type="button" className="quiet" onClick={() => check(demoLink("new-recipient@demo", chosen.name))}>A scammer’s code pasted over it</button></div>}
      </>}
      {error && <p className="inline-notice notice-error" role="alert">{language !== "en" && error !== words.noCamera && <>{words.failed}<br /></>}{error}</p>}
      <button type="button" className="quiet" onClick={() => dialog.current.close()}>{words.close}</button></>}
  </div></dialog>;
}

/* One card a shopkeeper can use by symbol, colour and voice. */
export function ShopCode({ api, shop, account, demo, payments, offline, rupees, clock }) {
  const [checking, setChecking] = useState(false);
  const [showing, setShowing] = useState(false);
  const [voice, setVoice] = useState(false);
  const [mute, setMute] = useState(false);
  const [example, setExample] = useState(false);
  const [language, setLanguage] = useLanguage();
  const words = languages[language];
  const seen = useRef(null);
  const quiet = example ? { hours: 3, received: 0, usual: 18 } : shop.quiet;
  const urgent = shop.alerts.find((alert) => alert.urgent);
  const warning = offline ? words.offline : urgent ? fill(words.urgent, { payee: urgent.name }) : quiet ? fill(words.quiet, quiet) :
    shop.alerts.length ? words.notice : "";
  const reminder = !warning && !shop.checked_today && !shop.closed_today ? words.morning : "";
  const say = (text) => setMute(!speak(text, language, { queue: true }));
  useEffect(() => {
    const credited = payments.filter((item) => item.status === "settled");
    const fresh = seen.current ? credited.filter((item) => !seen.current.has(item.id)) : [];
    seen.current = new Set(credited.map((item) => item.id));
    if (voice) for (const item of fresh.reverse()) say(fill(words.received, { amount: item.amount / 100 }));
  }, [payments]);
  // Repeat a danger until it is dealt with. Say a gentle reminder once.
  useEffect(() => {
    if (!voice || !(warning || reminder)) return undefined;
    say(warning || reminder);
    if (!warning) return undefined;
    const timer = setInterval(() => say(warning), 120000);
    return () => clearInterval(timer);
  }, [voice, warning, reminder, language]);
  return <section className="shop-code" lang={language} aria-labelledby="shop-code-title">
    <LanguagePicker value={language} onChange={setLanguage} />
    <h2 id="shop-code-title">{words.title}</h2>
    {warning && <div className={`qr-alert ${urgent || quiet || offline ? "" : "qr-notice"}`} role="alert"><span aria-hidden="true">{offline ? "📵" : "⚠"}</span><strong>{warning}</strong></div>}
    <div className="shop-today"><span>{words.today}</span><strong>{rupees(shop.today.amount)}</strong>
      <small>{shop.today.last ? `✓ ${words.last} ${clock(shop.today.last)}` : words.none}</small></div>
    <button type="button" className={`primary full-width shop-check ${warning && !offline ? "qr-stop" : ""}`} onClick={() => setChecking(true)}>🔍 {words.check}</button>
    <p className={shop.checked_today ? "shop-done" : "shop-due"}>{shop.checked_today ? `✓ ${words.done}` : shop.closed_today ? words.closedNote : `○ ${words.morning}`}</p>
    {quiet && !example && <button type="button" className="quiet" onClick={() => api("/api/receiver/closed-today", {}).catch(() => {})}>{words.closed}</button>}
    <button type="button" className="quiet shop-voice" aria-pressed={voice} onClick={() => {
      if (voice) window.speechSynthesis?.cancel();
      else say(fill(words.received, { amount: 10 }));
      setVoice(!voice);
    }}>{voice ? `🔊 ${words.voiceOn}` : `🔈 ${words.voiceOff}`}</button>
    {mute && <p className="muted">{words.noVoice}</p>}
    <p className="qr-tip">{words.trust}</p>
    <button type="button" className="quiet" aria-expanded={showing} onClick={() => setShowing(!showing)}>▣ {showing ? words.hide : words.show}</button>
    {showing && <><QrImage text={demoLink(shop.address, shop.name, shop.screen_code)} label={shop.name} />
      <button type="button" className="quiet" onClick={() => window.print()}>🖨 {words.print}</button></>}
    {createPortal(<div className="print-sheet" aria-hidden="true"><h1>{shop.name}</h1><QrImage text={demoLink(shop.address, shop.name)} label="" /><p>{shop.address}</p></div>, document.body)}
    {demo && <button type="button" className="quiet demo-example" aria-pressed={example} onClick={() => setExample(!example)}>{example ? "Hide the example" : "Simulator: show an example of payments stopping"}</button>}
    {checking && <QrCheck api={api} shopkeeper ownShop={account} demo={demo} onClose={() => setChecking(false)} />}
  </section>;
}
