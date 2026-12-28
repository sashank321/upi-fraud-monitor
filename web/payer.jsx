import { useEffect, useRef, useState } from "react";
import { activityTime, displayMoney, isPendingPayment, timeLeft } from "./common.jsx";
import { payerWords } from "./payer-words.mjs";
import { fill, speak, voices } from "./speech.jsx";

const rupees = (paise) => displayMoney(paise).replace(/\.00$/, "");
export const factText = (fact, words) => fill(words[fact.code] || "", { ...fact, usual: fact.usual ? rupees(fact.usual) : "" });

/* Say a message aloud, and explain when the phone has no voice for the language. */
function Spoken({ text, language }) {
  const [mute, setMute] = useState(false);
  useEffect(() => { setMute(!speak(text, language)); return () => window.speechSynthesis?.cancel(); }, [text, language]);
  return <><button type="button" className="quiet" onClick={() => setMute(!speak(text, language))}>🔊 {voices[language][2]}</button>
    {mute && <p className="muted">{payerWords[language].noVoice}</p>}</>;
}

/* Only the payer knows whether someone is pushing them. Ask before the money moves. */
export function PayerQuestion({ ask, name, language, onAnswer, onReport, onSave, onClose }) {
  const words = payerWords[language];
  const dialog = useRef(null);
  const heading = useRef(null);
  const [pressured, setPressured] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const needsChoice = ask.needs.includes("own_choice");
  const needsPassword = ask.needs.includes("password");
  const facts = ask.facts.map((fact) => factText(fact, words)).filter(Boolean);
  useEffect(() => { dialog.current.showModal(); }, []);
  useEffect(() => { heading.current?.focus(); }, [pressured]);
  const text = pressured ? `${words.stop} ${words.stopText} ${words.bankTip}` : [words.question, ...facts, needsChoice ? words.ask : words.password].join(" ");
  async function answer(event) {
    event?.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try { await onAnswer({ ...(needsChoice ? { own_choice: true } : {}), ...(needsPassword ? { password } : {}) }); }
    catch (problem) { setError(problem.message); setPassword(""); }
    finally { setBusy(false); }
  }
  return <dialog ref={dialog} className="modal" aria-labelledby="payer-question" onClose={onClose} onCancel={(event) => { if (busy) event.preventDefault(); }}>
    <div className={`modal-box payer-question ${pressured ? "payer-stop" : ""}`} lang={language}>
      <span className="payer-symbol" aria-hidden="true">{pressured ? "✕" : "!"}</span>
      {pressured ? <><h2 id="payer-question" ref={heading} tabIndex={-1}>{words.stop}</h2><p>{words.stopText}</p><p>{words.bankTip}</p><Spoken text={text} language={language} />
        <button type="button" className="danger" onClick={onReport}>{words.stopReport}</button>
        <button type="button" className="quiet" onClick={() => dialog.current.close()}>{words.stopClose}</button></> :
      <form onSubmit={answer}><h2 id="payer-question" ref={heading} tabIndex={-1}>{words.question}</h2>
        <p>{fill(words.sending, { amount: rupees(ask.paise), name })}</p>
        {facts.length > 0 && <ul>{facts.map((fact) => <li key={fact}>{fact}</li>)}</ul>}<Spoken text={text} language={language} />
        {needsPassword && <><label htmlFor="new-phone-password">{words.password}</label>
          <input id="new-phone-password" type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} /><small>{words.passwordNote}</small></>}
        {error && <p className="inline-notice notice-error" role="alert">{error}</p>}
        {needsChoice ? <><strong className="payer-ask">{words.ask}</strong>
          <button type="button" className="danger" disabled={busy} onClick={() => setPressured(true)}>{words.told}</button>
          {/* Clear ways out stopped far more scams than warning text. See Akesson et al. in docs/UPI-FRAUD-RESEARCH.md. */}
          <button type="button" className="payer-later" disabled={busy} onClick={onSave}>🕒 {words.later}</button>
          <button type="submit" className="quiet" disabled={busy}>{words.own}</button></> : <button type="submit" className="primary" disabled={busy}>{words.confirm}</button>}
        <button type="button" className="quiet" disabled={busy} onClick={() => dialog.current.close()}>{words.leave}</button></form>}
    </div></dialog>;
}

/* For someone who has already paid a scammer. */
export function ScamHelp({ payment, address, language, simulated, onReport, onClose }) {
  const words = payerWords[language];
  const dialog = useRef(null);
  const details = useRef(null);
  const [copied, setCopied] = useState(false);
  useEffect(() => { dialog.current.showModal(); }, []);
  const lines = [[words.amount, displayMoney(payment.amount)], [words.person, payment.recipient], [words.reportedName, address],
    [words.time, activityTime.format(payment.created_at * 1000)], [words.reference, payment.id]];
  const steps = [words.help1, words.help2, words.help3, words.help4];
  return <dialog ref={dialog} className="modal" aria-labelledby="scam-help" onClose={onClose}><div className="modal-box payer-question payer-stop" lang={language}>
    <span className="payer-symbol" aria-hidden="true">☎</span><h2 id="scam-help">{words.help}</h2>
    <ol>{steps.map((step) => <li key={step}>{step}</li>)}</ol><Spoken text={[words.help, ...steps].join(" ")} language={language} />
    {simulated ? <p className="inline-notice">{words.simulated}</p> : <a className="danger link-button" href="tel:1930">1930</a>}
    <a className="quiet link-button" href="https://cybercrime.gov.in" target="_blank" rel="noopener noreferrer">cybercrime.gov.in ↗</a>
    <strong>{words.details}</strong><dl ref={details}>{lines.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    <button type="button" className="quiet" onClick={async () => {
      try { await navigator.clipboard.writeText(lines.map(([label, value]) => `${label}: ${value}`).join("\n")); setCopied(true); }
      catch { const range = document.createRange(); range.selectNodeContents(details.current); getSelection().removeAllRanges(); getSelection().addRange(range); }
    }}>{copied ? `✓ ${words.copied}` : words.copy}</button>
    <button type="button" className="quiet" onClick={() => onReport(payment.payee)}>{words.block}</button>
    <button type="button" className="quiet" onClick={() => dialog.current.close()}>{words.close}</button></div></dialog>;
}

const state = (payment) => payment.cancelled_by ? "cancelled" : payment.status === "settled" ? "paid" :
  !isPendingPayment(payment) ? "returned" : payment.cooling_off ? "waiting" : "checking";

export function StateBadge({ payment, words }) {
  const name = state(payment);
  return <span className={`badge ${{ paid: "settled", waiting: "held", checking: "screening" }[name] || "cancelled"}`}>{words[name]}</span>;
}

/* What happened to the money, in one place, for the receipt and the history. */
export function Outcome({ payment, words }) {
  if (isPendingPayment(payment)) {
    return payment.cooling_off && payment.release_after ? <p className="payer-wait">{fill(words.wait, { time: timeLeft(payment.release_after) })}</p> :
      payment.release_after ? <p>{words.waiting} · {timeLeft(payment.release_after)}</p> : null;
  }
  if (payment.status === "settled" || payment.cancelled_by) return null;
  const facts = payment.return_reason === "safety" ? [] : (payment.facts || []).filter((fact) => fact.code !== "first_payment").map((fact) => factText(fact, words));
  const reason = { safety: words.safety, unavailable: words.unavailable, too_late: words.late }[payment.return_reason] || (payment.status === "expired" ? words.late : facts.length ? "" : words.other);
  return <div className="payer-reason"><strong>{words.why}</strong>
    {reason && <p>{reason}</p>}{facts.length > 0 && !reason && <ul>{facts.map((fact) => <li key={fact}>{fact}</li>)}</ul>}
    <p>{words.safe}{facts.length > 0 && !reason ? ` ${words.doubt}` : ""}{payment.return_reason === "rules" && !risky(payment) ? ` ${words.meet}` : ""}</p></div>;
}

const risky = (payment) => payment.facts?.some((fact) => ["reported", "swapped_qr"].includes(fact.code));

/* Kept on this browser only, for a week. Opening one goes through every check again. */
const savedKey = (user) => `upi-saved-${user}`;
export function savedPayments(user) {
  try {
    const items = JSON.parse(localStorage.getItem(savedKey(user)));
    return Array.isArray(items) ? items.filter((item) => typeof item?.payee === "string" && typeof item.amount === "string" && item.at > Date.now() - 7 * 86400000).slice(0, 5) : [];
  } catch { return []; }
}
export function keepPayments(user, items) {
  try { localStorage.setItem(savedKey(user), JSON.stringify(items.slice(0, 5))); } catch { /* It stays on the page for this visit. */ }
  return items.slice(0, 5);
}
export function SavedPayments({ items, names, words, onOpen, onForget }) {
  return items.length ? <div className="saved-payments">{items.map((item) => <div className="transfer-row payer-row" key={item.at}>
    <span className="transfer-identity"><span className="transfer-avatar" aria-hidden="true">🕒</span><span><strong>{names[item.payee] || item.payee}</strong><small>{words.saved}</small></span></span>
    <span className="transfer-side"><strong>₹{item.amount}</strong></span>
    <div className="payer-actions"><button type="button" className="quiet" onClick={() => onOpen(item)}>{words.open}</button><button type="button" className="quiet" onClick={() => onForget(item)}>{words.forget}</button></div></div>)}</div> : null;
}

/* Warnings only. In our tests a green mark would have sat on more risky payments than ordinary ones. */
export function RecipientWarning({ warning, words }) {
  return warning ? <span className={`recipient-warning ${warning}`}>{warning === "reported" ? `✕ ${words.isReported}` : `! ${words.isNew}`}</span> : null;
}

export function PaymentHistory({ payments, words, stops, onCancel, onRetry, onReport, onHelp, retriedId }) {
  if (!payments.length) return <p className="empty-state">{words.none}</p>;
  return <div className="transfer-list">{payments.map((item) => <div className="transfer-row payer-row" key={item.id}>
    <span className="transfer-identity"><span className="transfer-avatar" aria-hidden="true">{{ paid: "✓", returned: "↶", cancelled: "↶", waiting: "…", checking: "…" }[state(item)]}</span>
      <span><strong>{item.recipient}</strong><small>{activityTime.format(item.created_at * 1000)}{item.retry_of ? " · Confirmed retry" : item.retry_id || retriedId === item.id ? " · Retried" : ""}</small></span></span>
    <span className="transfer-side"><strong>{displayMoney(item.amount)}</strong><StateBadge payment={item} words={words} /></span>
    <Outcome payment={item} words={words} />
    <div className="payer-actions">
      {onCancel && isPendingPayment(item) && <><button type="button" className="quiet" onClick={() => onCancel(item)}>{words.cancel}</button>
        <button type="button" className="quiet" onClick={() => onReport(item.payee)}>{words.report}</button></>}
      {item.status === "settled" && <button type="button" className="payer-wrong" onClick={() => onHelp(item)}>{words.wrong}</button>}
      {/* A retry button beside a scam warning would invite the same mistake. */}
      {/* The same facts would return it again. */}
      {onRetry && !risky(item) && item.return_reason !== "rules" && !stops?.[item.payee] && item.status === "cancelled" && !item.cancelled_by && !item.safety_review?.length && !item.retry_id && retriedId !== item.id &&
        <button type="button" className="quiet" onClick={() => onRetry(item)}>{words.retry}</button>}
      <details className="receipt-reference"><summary>{words.reference}</summary>
        <input aria-label={words.reference} value={item.id} readOnly onFocus={(event) => event.target.select()} /></details></div>
  </div>)}</div>;
}
