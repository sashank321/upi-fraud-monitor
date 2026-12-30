import { Icon } from "../web/icons.jsx";
import { StrictMode, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { cleanAddress, judge, readCode } from "./code.mjs";
import { findCodes, WAYS } from "./scan.mjs";
import { addCheck, addCode, dayStatus, lastDays, load, reminderLink, removeCode, save } from "./store.mjs";
import { Practice } from "../web/practice.jsx";
import { shopWords } from "../web/shop-words.mjs";
import { fill, languages } from "./words.mjs";

const PHOTO_AGE = 3 * 60 * 1000;
// Reading the property itself throws when a browser blocks storage.
const storage = (() => { try { return window.localStorage; } catch { return null; } })();
const steps = ["s1", "s2", "s3", "s4"];

function speak(text, language) {
  const synth = window.speechSynthesis;
  if (!synth) return false;
  const voices = synth.getVoices();
  const voice = voices.find((item) => item.lang.replace("_", "-").toLowerCase().startsWith(language));
  if (voices.length && !voice) return false;
  const speech = new SpeechSynthesisUtterance(text);
  speech.lang = languages[language].voice;
  if (voice) speech.voice = voice;
  synth.cancel();
  synth.speak(speech);
  return true;
}

function Scanner({ words, onRead, onBack }) {
  const video = useRef(null);
  const read = useRef(onRead);
  read.current = onRead;
  const [blocked, setBlocked] = useState(false);
  const [error, setError] = useState("");
  const [slow, setSlow] = useState(false);
  const [reading, setReading] = useState(false);
  useEffect(() => {
    let stream;
    let timer;
    let stopped = false;
    let firstSeen = 0;
    let frame = 0;
    let seenAt = 0;
    const found = new Set();
    const hint = setTimeout(() => setSlow(true), 8000);
    async function look() {
      const view = video.current;
      if (stopped || !view) return;
      if (view.videoWidth && !document.hidden) {
        for (const text of await findCodes(view, view.videoWidth, view.videoHeight, frame++)) found.add(text);
        if (stopped) return;
        if (found.size && !firstSeen) { firstSeen = Date.now(); seenAt = frame; }
        // Keep looking briefly, because a fake code may sit beside the genuine one.
        if (firstSeen && Date.now() - firstSeen > 700 && frame - seenAt >= WAYS.length) return read.current([...found]);
      }
      timer = setTimeout(look, 180);
    }
    (async () => {
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error("unavailable");
        stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: "environment", width: { ideal: 1280 }, height: { ideal: 720 } } });
        if (stopped) return stream.getTracks().forEach((track) => track.stop());
        video.current.srcObject = stream;
        await video.current.play();
        look();
      } catch { if (!stopped) setBlocked(true); }
    })();
    return () => { stopped = true; clearTimeout(timer); clearTimeout(hint); stream?.getTracks().forEach((track) => track.stop()); };
  }, []);
  async function photo(event) {
    const [file] = event.target.files;
    event.target.value = "";
    if (!file) return;
    // An old gallery photo would say nothing about the counter today.
    if (Math.abs(Date.now() - file.lastModified) > PHOTO_AGE) return setError(words.oldPhoto);
    setError("");
    setReading(true);
    // Let the message appear before the phone gets busy.
    await new Promise((done) => setTimeout(done, 60));
    try {
      const image = await createImageBitmap(file);
      const texts = await findCodes(image, image.width, image.height);
      image.close();
      if (texts.length) onRead(texts); else setError(words.noCode);
    } catch { setError(words.noCode); }
    finally { setReading(false); }
  }
  return <section className="scanner"><h1>{words.camera}</h1>
    {blocked ? <p className="note warn" role="alert">{words.noCamera}</p> : <div className="view"><video ref={video} muted playsInline aria-label={words.camera} /><span aria-hidden="true" /></div>}
    {reading ? <p className="note" role="status"><Icon name="waiting" /> {words.reading}</p> : error ? <p className="note warn" role="alert">{error}</p> : slow && !blocked && <p className="note" role="status">{words.light}</p>}
    <label className="button plain"><Icon name="camera" /> {words.photo}<input type="file" accept="image/*" capture="environment" onChange={photo} /></label>
    <button type="button" className="plain" onClick={onBack}>← {words.back}</button></section>;
}

function App() {
  const [data, setData] = useState(() => {
    const saved = load(storage);
    const guess = (navigator.languages || []).map((item) => item.slice(0, 2)).find((item) => languages[item]);
    return { ...saved, language: languages[saved.language] ? saved.language : guess || "en" };
  });
  const [screen, setScreen] = useState("home");
  const [result, setResult] = useState(null);
  const [fresh, setFresh] = useState(null);
  const [typed, setTyped] = useState("");
  const [problem, setProblem] = useState("");
  const [mute, setMute] = useState(false);
  const words = languages[data.language];
  const status = dayStatus(data);
  const heading = useRef(null);
  function keep(next) {
    setData(next);
    const stored = save(storage, next);
    setProblem(stored ? "" : "noSave");
    return stored;
  }
  const spoken = screen === "result" ? [words[result.key], ...(result.verdict === "bad" ? steps.map((step) => words[step]) : [])].join(" ") :
    screen === "source" ? `${words.source} ${words.source2}` : screen === "confirm" ? words.confirm : screen === "saved" ? words.saved : "";
  useEffect(() => {
    document.documentElement.lang = data.language;
    document.title = words.title;
    heading.current?.focus();
    window.speechSynthesis?.cancel();
    if (spoken) setMute(!speak(spoken, data.language)); else setMute(false);
  }, [screen, result, data.language]);
  // A new day must show as unchecked when the phone was left open overnight.
  const [, tick] = useState(0);
  useEffect(() => {
    const wake = () => tick((value) => value + 1);
    document.addEventListener("visibilitychange", wake);
    const timer = setInterval(wake, 60000);
    return () => { document.removeEventListener("visibilitychange", wake); clearInterval(timer); };
  }, []);
  function checked(texts) {
    const found = judge(texts, data.codes);
    const key = found.verdict === "good" ? "good" : found.verdict === "unclear" ? "unclear" : found.reason === "stranger" ? "bad" : found.reason;
    if (found.verdict !== "unclear") keep(addCheck(data, found));
    navigator.vibrate?.(found.verdict === "bad" ? [300, 120, 300, 120, 300] : 80);
    setResult({ ...found, key });
    setScreen("result");
  }
  function enrol(texts) {
    try {
      const codes = texts.map(readCode);
      if (new Set(codes.map((item) => item.address)).size !== 1) throw new Error("several");
      setFresh(codes[0]); setProblem(""); setScreen("confirm");
    } catch { setProblem("unclear"); setScreen("source"); }
  }
  const listen = spoken && <><button type="button" className="plain" onClick={() => setMute(!speak(spoken, data.language))}><Icon name="speaker" /> {words.listen}</button>
    {mute && <p className="note">{words.noVoice}</p>}</>;
  const home = () => { setProblem(""); setScreen("home"); };
  return <main>
    <nav aria-label="Language">{Object.entries(languages).map(([key, item]) => <button type="button" key={key} lang={key} aria-pressed={data.language === key}
      onClick={() => keep({ ...data, language: key })}>{item.label}</button>)}</nav>
    {problem && screen !== "add" && <p className="note warn" role="alert">{words[problem]}</p>}
    {screen === "home" && <section><h1 ref={heading} tabIndex={-1}>{words.title}</h1>
      {data.codes.length === 0 ? <><p className="lead">{words.intro}</p><button type="button" className="big" onClick={() => setScreen("source")}>{words.start}</button></> : <>
        <div className={`status ${status.state}`} role="status"><span aria-hidden="true">{{ due: "?", done: "✓", danger: "✕" }[status.state]}</span><strong>{words[status.state]}</strong>
          {status.state === "done" && status.total > 1 && <small>{fill(words.seen, status)}</small>}</div>
        <button type="button" className="big" onClick={() => setScreen("check")}><Icon name="search" /> {words.check}</button>
        <div className="week"><p>{words.week}</p><ol>{lastDays(data).map((item) => <li key={item.day} className={item.state}><span className="hidden">{item.day} {words[{ none: "dayNone", done: "dayDone", danger: "dayDanger" }[item.state]]}</span>
          <span aria-hidden="true">{{ none: "–", done: "✓", danger: "✕" }[item.state]}</span></li>)}</ol></div>
        <a className="button plain" href={reminderLink(words.remindTitle)} target="_blank" rel="noopener noreferrer"><Icon name="clock" /> {words.remind}</a>
        <button type="button" className="plain" onClick={() => setScreen("codes")}><Icon name="scan" /> {words.codes} ({data.codes.length})</button></>}
      <button type="button" className="plain" onClick={() => setScreen("practice")}><Icon name="target" /> {shopWords[data.language].practise}</button>
      <p className="small"><Icon name="lock" /> {words.private}</p></section>}
    {screen === "practice" && <Practice language={data.language} onClose={home} />}
    {screen === "source" && <section><h1 ref={heading} tabIndex={-1}>{words.start}</h1><p className="note warn"><Icon name="warning" /> {words.source}</p><p className="lead">{words.source2}</p>{listen}
      <button type="button" className="big" onClick={() => { setProblem(""); setScreen("add"); }}>{words.ready}</button>
      <details><summary>{words.type}</summary><form onSubmit={(event) => {
        event.preventDefault();
        const address = cleanAddress(typed);
        if (!address) return setProblem("badId");
        setFresh({ address, name: "" }); setProblem(""); setScreen("confirm");
      }}><label htmlFor="upi-id">UPI ID</label><input id="upi-id" value={typed} onChange={(event) => setTyped(event.target.value)} autoCapitalize="none" autoCorrect="off" spellCheck="false" placeholder="name@bank" />
        <button type="submit">{words.ok}</button></form></details>
      <button type="button" className="plain" onClick={home}>← {words.back}</button></section>}
    {screen === "add" && <Scanner words={words} onRead={enrol} onBack={() => setScreen("source")} />}
    {screen === "confirm" && <section><h1 ref={heading} tabIndex={-1}>{words.confirm}</h1><p className="identity"><strong>{fresh.address}</strong>{fresh.name && <span>{fresh.name}</span>}</p>{listen}
      <button type="button" className="big" onClick={() => {
        if (data.codes.some((item) => item.address === fresh.address)) { setProblem("already"); setScreen("home"); return; }
        if (data.codes.length >= 12) { setProblem("full"); setScreen("home"); return; }
        if (keep(addCode(data, fresh))) { navigator.storage?.persist?.().catch(() => {}); setTyped(""); setScreen("saved"); }
      }}>✓ {words.yes}</button><button type="button" className="plain" onClick={() => setScreen("source")}>✕ {words.no}</button></section>}
    {screen === "saved" && <section className="center"><span className="mark good" aria-hidden="true">✓</span><h1 ref={heading} tabIndex={-1}>{words.saved}</h1>{listen}
      <button type="button" className="big" onClick={home}>{words.ok}</button><button type="button" className="plain" onClick={() => setScreen("source")}>+ {words.add}</button></section>}
    {screen === "check" && <Scanner words={words} onRead={checked} onBack={home} />}
    {screen === "result" && <section className="center"><span className={`mark ${result.verdict}`} aria-hidden="true">{{ good: "✓", bad: "✕", unclear: "?" }[result.verdict]}</span>
      <h1 ref={heading} tabIndex={-1} className={result.verdict} role="alert">{words[result.key]}</h1>
      {result.address && <p className="identity"><strong>{result.address}</strong>{result.name && result.verdict === "bad" && <span>“{result.name}”</span>}</p>}
      {result.verdict === "good" && result.amount > 0 && <p className="note warn">{fill(words.fixed, { amount: result.amount })}</p>}{listen}
      {result.verdict === "bad" && <><ol className="steps">{steps.map((step) => <li key={step}>{words[step]}</li>)}</ol><a className="button big danger" href="tel:1930"><Icon name="phone" /> {words.call}</a></>}
      {result.verdict === "good" ? <><h2>{words.all}</h2><button type="button" onClick={() => setScreen("check")}>{words.more}</button><button type="button" className="plain" onClick={home}>{words.finish}</button></> :
        <><button type="button" onClick={() => setScreen("check")}>{words.again}</button><button type="button" className="plain" onClick={home}>← {words.back}</button></>}</section>}
    {screen === "codes" && <section><h1 ref={heading} tabIndex={-1}>{words.codes}</h1><ul className="codes">{data.codes.map((item) => <li key={item.address}><p className="identity"><strong>{item.address}</strong><span>{item.name}</span></p>
      <button type="button" className="plain" onClick={() => { if (window.confirm(`${words.sure}\n${item.address}`)) keep(removeCode(data, item.address)); }}>{words.remove}</button></li>)}</ul>
      <button type="button" onClick={() => setScreen("source")}>+ {words.add}</button><button type="button" className="plain" onClick={home}>← {words.back}</button></section>}
  </main>;
}

createRoot(document.getElementById("root")).render(<StrictMode><App /></StrictMode>);
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("sw.js").catch(() => {});
