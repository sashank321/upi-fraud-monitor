import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import SpotlightCard from "./react-bits/SpotlightCard.jsx";
import GradientText from "./react-bits/GradientText.jsx";
import GlassSurface from "./react-bits/GlassSurface.jsx";
import SlideCommit from "./react-bits/SlideCommit.jsx";
import Stepper, { Step } from "./react-bits/Stepper.jsx";
import holdout from "./holdout-summary.json";
import { QrCheck, ShopCode } from "./qr.jsx";
import "./app.css";
import "./workspace.css";
import "./design.css";
import "./payments-workspace.css";
import "./guide.css";

const views = { sender: "Sender", receiver: "Receiver", bank: "Bank operations", guide: "How it works" };
const icons = { sender: "↗", receiver: "↙", bank: "◎", guide: "≡" };
const role = location.pathname.slice(1) || "login";
const parameters = new URLSearchParams(location.search);
const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const displayMoney = (amount) => amount === undefined ? "—" : money.format(amount / 100);
const timestamp = (seconds) => new Date(seconds * 1000).toLocaleTimeString("en-IN");
const activityTime = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric",
  hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
const statuses = { screening: "Screening", held: "Held for agent review", settled: "Settled",
  cancelled: "Reversed", cancelled_by_sender: "Cancelled by sender", expired: "Expired and refunded" };
const paymentStatus = (payment) => payment?.cancelled_by ? "cancelled_by_sender" : payment?.status;
const returnReasons = {
  safety: "A safety report stopped this payment before credit.",
  unavailable: "A required check was unavailable. This does not mean the recipient committed fraud.",
  insufficient_support: "Too few reviewers could confirm the payment. Check the request before trying again.",
  too_late: "The review finished too late to give you time to cancel.",
  review: "The review could not clear this payment. Check the recipient and amount before trying again.",
};
const isPendingPayment = (payment) => ["screening", "held"].includes(payment?.status);
const timeLeft = (deadline) => {
  const seconds = Math.max(0, Math.ceil(deadline - Date.now() / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};
const layaModel = "convaiinnovations/laya";
const isPreviousDecision = (turn) => turn.agent === "laya" && turn.model !== layaModel;

async function api(path, body, { signal, headers } = {}) {
  const response = await fetch(path, { signal, ...(body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body),
  }) });
  const data = response.headers.get("Content-Type")?.startsWith("application/json") ? await response.json() : null;
  if (!response.ok) throw Object.assign(new Error(data?.error || "The workspace is busy or unavailable. Try again shortly."),
    { status: response.status });
  if (!data) throw new Error("Could not read the workspace response.");
  return data;
}

function useFeed(path, interval = 0, retain = false) {
  const [value, setValue] = useState({ data: null, error: "", path });
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let timer;
    async function poll() {
      try {
        const data = await api(path, undefined, { signal: controller.signal });
        if (!controller.signal.aborted) setValue({ data, error: "", path });
      } catch (error) {
        if (controller.signal.aborted) return;
        if ([401, 403].includes(error.status)) location.replace("/");
        else setValue((current) => ({ data: current.path === path ? current.data : null, error: error.message, path }));
      }
      if (interval && !controller.signal.aborted) timer = setTimeout(poll, document.hidden ? Math.max(5000, interval) : interval);
    }
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [path, interval]);
  return value.path === path || retain ? value : { data: null, error: "" };
}

function Card({ children, dark = false, className = "", ...props }) {
  return <SpotlightCard theme={dark ? "dark" : "light"} spotlightColor={dark ? "#8979f2" : "#a294ff"}
    intensity={.3} proximity={28} className={`panel bit-panel ${dark ? "bit-dark" : ""} ${className}`} {...props}>
    {children}
  </SpotlightCard>;
}

function Intro({ title, children, action }) {
  return <section className="page-heading"><div><h1>{title}</h1>
    <p>{children}</p></div>{action}</section>;
}

function Notice({ children, error = false }) {
  return children ? <p className={`inline-notice ${error ? "notice-error" : ""}`} role="status">{children}</p> : null;
}

function Badge({ status }) {
  return <span className={`badge ${status}`}>{statuses[status] || status}</span>;
}

function Login({ accounts, choice, allowRemember }) {
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [username, setUsername] = useState(choice || "bank");
  useEffect(() => { if (choice) { setUsername(choice); setPassword(""); } }, [choice]);
  async function signIn(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const { user } = await api("/api/login", { username, password, remember: allowRemember && remember });
      const next = parameters.get("next");
      location.replace(user.role === "bank" && /^\/bank\?case=[a-f0-9]{32}$/i.test(next || "") ? next : "/" + user.role);
    } catch (error) {
      setError(error.message);
      setBusy(false);
    }
  }
  return <div className="access-panel react-login">
    <Card dark className="access-info"><div><span className="mark" aria-hidden="true"><span /><span /><span /></span>
      <h1><GradientText colors={["#ffffff", "#d9e5ff", "#91c6ff"]} animationSpeed={18}>UPI Fraud Monitor</GradientText></h1>
      <p>Make a simulated payment and see how the bank goes from screening to credit or refund.</p></div>
      <div className="login-route" aria-hidden="true"><span>Screen</span><i /><span>Review</span><i /><span>Settle</span></div>
      <a href="/guide">See how it works ↗</a></Card>
    <div className="access-form"><h2>Sign in</h2>
      <p>{allowRemember ? "Sign in as the bank operator to use the role switcher." : "Use the credentials assigned to your account."}</p>
      <form onSubmit={signIn}>
        <label htmlFor="username">Demo account</label>
        <select id="username" name="username" autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)}>
          {accounts.map((account) => <option key={account.username} value={account.username}>{account.name} · {account.username}</option>)}
        </select>
        <label htmlFor="password">Password</label>
        <input id="password" name="password" type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
        {allowRemember && <label className="checkbox"><input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} /> Remember me on this browser</label>}
        <button className="primary full-width" disabled={busy || !accounts.length}>Sign in <span aria-hidden="true">↗</span></button>
      </form><Notice error>{error}</Notice></div>
  </div>;
}

function Switcher({ dialog, user, accounts, filter, setChoice }) {
  const [error, setError] = useState("");
  async function activate(account) {
    setError("");
    try {
      if (user?.username === account.username) location.assign("/" + account.role);
      else if (user?.can_switch) {
        const { user: active } = await api("/api/session/switch", { username: account.username });
        location.assign("/" + active.role);
      } else if (role === "login") {
        setChoice(account.username);
        dialog.current.close();
      } else {
        location.assign("/login?" + new URLSearchParams({ account: account.username, switch: "1" }));
      }
    } catch (error) { setError(error.message); }
  }
  async function signOut() {
    try { await api("/api/logout", {}); location.replace("/login"); }
    catch (error) { setError(error.message); }
  }
  return <dialog ref={dialog} className="modal" aria-labelledby="switch-title"><Card className="modal-box">
    <div className="modal-heading"><h2 id="switch-title">{user ? "Switch account" : "Choose an account"}</h2>
      <form method="dialog"><button className="quiet modal-close" aria-label="Close account picker">×</button></form></div>
    {Object.keys(views).filter((target) => target !== "guide" && (!filter || target === filter)).map((target) =>
      <div className="account-group" key={target}><h3>{views[target]}</h3>
        {accounts.filter((account) => account.role === target).map((account) => <button key={account.username} type="button"
          className="account-option" onClick={() => activate(account)}><span className="account-avatar" aria-hidden="true">{icons[target]}</span>
          <span className="account-option-text"><strong>{account.name}</strong><small>{account.username}</small></span>
          {account.username === user?.username && <span className="current-account">Current</span>}</button>)}
      </div>)}
    {user && <div className="modal-footer"><button className="quiet" type="button" onClick={signOut}>Log out</button></div>}
    <Notice error>{error}</Notice>
  </Card><form method="dialog" className="modal-backdrop" aria-hidden="true"><button tabIndex={-1} /></form></dialog>;
}

function Transfers({ items, current, choose, onRetry, onCancel, onReport, stops, pendingRetryOf, incoming = false, references = false, empty = "No payments yet." }) {
  if (!items.length) return <p className="empty-state">{empty}</p>;
  return <div className="transfer-list">{items.map((item) => {
    const content = <><span className="transfer-identity"><span className="transfer-avatar" aria-hidden="true">{incoming ? "↙" : "↗"}</span>
      <span><strong>{incoming ? "Incoming transfer" : item.recipient}</strong><small>{activityTime.format(item.created_at * 1000)}
      {item.retry_of ? " · Confirmed retry" : item.retry_id || pendingRetryOf === item.id ? " · Retried" : ""}</small></span>
      </span><span className="transfer-side"><strong>{displayMoney(item.amount)}</strong>
        {incoming ? <span className={`badge ${item.status}`}>{item.status === "settled" ? "Credited" : isPendingPayment(item) ? "Awaiting credit" : "No credit"}</span>
          : <Badge status={paymentStatus(item)} />}</span></>;
    return choose ? <button className={`transfer-row ${current === item.id ? "selected" : ""}`} aria-pressed={current === item.id}
      key={item.id} onClick={() => choose(item.id)}>{content}</button> :
      <div className="transfer-row" key={item.id}>{content}
        {references && <details className="receipt-reference"><summary>Payment reference</summary>
          {item.return_reason && <p>{returnReasons[item.return_reason]}</p>}
          <input aria-label="Payment reference" value={item.id} readOnly onFocus={(event) => event.target.select()} /></details>}
        {onCancel && isPendingPayment(item) && <div className="pending-payment"><PendingPayment payment={item} onCancel={onCancel} onReport={onReport} /></div>}
        {onRetry && !stops?.[item.payee] && item.status === "cancelled" && !item.cancelled_by && !item.safety_review?.length && !item.retry_id && pendingRetryOf !== item.id &&
          <button type="button" className="quiet retry-payment-button" onClick={() => onRetry(item)}>Retry payment</button>}
      </div>;
  })}</div>;
}

function amountInPaise(value) {
  const text = value.trim().replace(/^₹\s*/, "");
  if (!/^(?:\d{1,6}|\d{1,3},\d{3}|\d{1,2},\d{2},\d{3})(?:\.\d{1,2})?$/.test(text)) return null;
  const [whole, fraction = ""] = text.replaceAll(",", "").split(".");
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
}

function PendingPayment({ payment, onCancel, onReport }) {
  const reasons = payment.hold_reasons?.length ? payment.hold_reasons : payment.safety_review;
  return <>
    {reasons?.length > 0 ? <ul>{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul> :
      <p>{payment.status === "held" ? "This transfer needs a closer look before credit can post." : "Checking the payment before credit posts."}</p>}
    {payment.release_after ? <p>Review complete. Credit can post in {timeLeft(payment.release_after)}.</p> :
      payment.expires_at && <p>Review deadline in {timeLeft(payment.expires_at)}. It may finish sooner.</p>}
    <button type="button" className="quiet" onClick={() => onCancel(payment)}>Cancel payment</button>
    {onReport && <button type="button" className="text-action" onClick={() => onReport(payment.payee)}>Report a scam concern</button>}
  </>;
}

function CancelPayment({ payment, onClose, onCancelled }) {
  const dialog = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { dialog.current.showModal(); }, []);
  async function cancel(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/transfers/" + payment.id + "/cancel", {});
      onCancelled(payment);
      dialog.current.close();
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <dialog ref={dialog} className="modal" aria-labelledby="cancel-payment-title" onClose={onClose}
    onCancel={(event) => { if (busy) event.preventDefault(); }}>
    <Card className="modal-box">
      <h2 id="cancel-payment-title">Cancel this payment?</h2>
      <p><strong>{displayMoney(payment.amount)} to {payment.recipient}</strong></p>
      <p>If the payment is still pending, the reservation returns to your available balance.</p>
      <form className="balance-reset-actions" onSubmit={cancel}>
        <button type="button" className="quiet" autoFocus disabled={busy} onClick={() => dialog.current.close()}>Go back</button>
        <button type="submit" className="primary" disabled={busy}>{busy ? "Cancelling…" : "Confirm cancellation"}</button>
      </form>
      <Notice error>{error}</Notice>
    </Card>
  </dialog>;
}

function RetryPayment({ payment, onClose, onSubmitted }) {
  const dialog = useRef(null);
  const [amount, setAmount] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const amountMatches = amountInPaise(amount) === payment.amount;
  useEffect(() => { if (!dialog.current.open) dialog.current.showModal(); }, []);
  async function retry(event) {
    event.preventDefault();
    if (busy || !confirmed || !amountMatches) return;
    setBusy(true);
    setError("");
    try {
      const result = await api("/api/transfers/" + payment.id + "/retry", {
        payee: payment.payee, amount: amountInPaise(amount), confirmed,
      });
      onSubmitted({ payee: payment.payee, recipient: payment.recipient, amount: payment.amount, ...result, retry_of: payment.id });
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <dialog ref={dialog} className="modal" aria-labelledby="retry-title" onClose={onClose}
    onCancel={(event) => { if (busy) event.preventDefault(); }}>
    <Card className="modal-box"><div className="modal-heading"><h2 id="retry-title">Retry reversed payment?</h2></div>
      <p><strong>{displayMoney(payment.amount)} to {payment.recipient}</strong></p>
      <p>The original stays reversed. We’ll screen the new payment again before the receiver can get credit.</p>
      <form className="retry-payment-form" onSubmit={retry}>
        <label htmlFor="retry-amount">Re-enter {(payment.amount / 100).toFixed(2)} to confirm the amount</label>
        <input id="retry-amount" value={amount} onChange={(event) => setAmount(event.target.value)}
          inputMode="decimal" autoComplete="off" maxLength={10} autoFocus required />
        <label className="checkbox"><input type="checkbox" checked={confirmed} required
          onChange={(event) => setConfirmed(event.target.checked)} /> I recognise the recipient and amount.</label>
        <div className="balance-reset-actions">
          <button type="button" className="quiet" disabled={busy} onClick={() => dialog.current.close()}>Cancel</button>
          <button type="submit" className="primary" disabled={busy || !confirmed || !amountMatches}>
            {busy ? "Submitting…" : "Confirm & resubmit"}
          </button>
        </div>
      </form><Notice error>{error}</Notice>
    </Card>
  </dialog>;
}

const requestKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),
  (byte) => byte.toString(16).padStart(2, "0")).join("");
const pendingTransferKey = "upi-pending-transfer";

function recoverTransfer() {
  try {
    const draft = JSON.parse(sessionStorage.getItem(pendingTransferKey));
    return draft && /^[a-f0-9]{32}$/.test(draft.key) && typeof draft.payee === "string"
      && amountInPaise(draft.amount) > 0 ? draft : null;
  } catch {
    return null;
  }
}

function rememberTransfer(draft) {
  try {
    if (draft) sessionStorage.setItem(pendingTransferKey, JSON.stringify(draft));
    else sessionStorage.removeItem(pendingTransferKey);
  } catch {
    // The current tab can still retry while the form stays mounted.
  }
}

function ControlSettings({ mode, controls, recipients, onClose, onSave }) {
  const dialog = useRef(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const asRupees = (paise) => paise == null ? "" : String(paise / 100);
  const [amounts, setAmounts] = useState(() => Object.fromEntries([
    ["per_payment", asRupees(controls.limits.per_payment)], ["daily", asRupees(controls.limits.daily)],
    ...recipients.map(({ id }) => [id, asRupees(controls.limits.recipients[id])]),
  ]));
  useEffect(() => { dialog.current.showModal(); }, []);
  async function save(event) {
    event.preventDefault();
    const payload = { action: mode, revision: controls.revision, password };
    if (mode === "limits") {
      const limits = Object.fromEntries(Object.entries(amounts).map(([key, amount]) =>
        [key, amount.trim() ? amountInPaise(amount) ?? 0 : null]));
      const { per_payment, daily, ...recipients } = limits;
      payload.limits = { per_payment, daily, recipients };
    }
    setBusy(true);
    setError("");
    try {
      onSave(await api("/api/sender/controls", payload));
      dialog.current.close();
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  const fields = [["per_payment", "Per payment"], ["daily", "Total per day"],
    ...recipients.map(({ id, name }) => [id, name + " per day"])];
  return <dialog ref={dialog} className="modal" aria-labelledby="payment-control-title" onClose={onClose}
    onCancel={(event) => { if (busy) event.preventDefault(); }}>
    <Card className="modal-box">
      <h2 id="payment-control-title">{mode === "limits" ? "Set outgoing payment limits" : "Resume outgoing payments"}</h2>
      <p>{mode === "limits" ? "Enter amounts in rupees. Leave a limit blank to remove it. Daily totals reset at midnight India time." :
        `After you confirm, payments stay paused for ${controls.resume_delay_seconds} seconds before resuming.`}</p>
      <form className="retry-payment-form" onSubmit={save}>
        {mode === "limits" && <div className="control-fields">{fields.map(([id, label]) =>
          <label key={id}>{label} (₹)<input inputMode="decimal" maxLength={10} placeholder="No limit" value={amounts[id]}
            onChange={(event) => setAmounts({ ...amounts, [id]: event.target.value })} /></label>)}</div>}
        <label htmlFor="control-password">Password you signed in with</label>
        <input id="control-password" type="password" autoComplete="current-password" required value={password}
          onChange={(event) => setPassword(event.target.value)} />
        <div className="balance-reset-actions">
          <button type="button" className="quiet" disabled={busy} onClick={() => dialog.current.close()}>Cancel</button>
          <button type="submit" className="primary" disabled={busy}>{busy ? "Saving…" : mode === "limits" ? "Save limits" : "Confirm resume"}</button>
        </div>
      </form><Notice error>{error}</Notice>
    </Card>
  </dialog>;
}

function PaymentControls({ controls, recipients, onChange }) {
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function pause() {
    setBusy(true);
    setError("");
    try {
      onChange(await api("/api/sender/controls", { action: "pause" }));
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  const resuming = controls.paused && controls.resume_at;
  const limitCount = Object.values(controls.limits.recipients).length;
  return <Card className="timeline"><div className="sender-balance-row">
    <div><h2>Payment controls</h2><p>{resuming ? `Outgoing payments resume in ${timeLeft(controls.resume_at)}.` :
      controls.paused ? "Stop Switch is on. New outgoing payments are paused." : "Stop Switch is off. Outgoing payments are enabled."}</p></div>
    <div className="control-actions">
      <button type="button" className="quiet" onClick={() => setEditing({ mode: "limits", controls })}>Edit limits</button>
      {controls.paused && !resuming ?
        <button type="button" className="quiet" onClick={() => setEditing({ mode: "resume", controls })}>Resume outgoing payments</button> :
        <button type="button" className="quiet" disabled={busy} onClick={pause}>{resuming ? "Keep payments paused" : "Pause outgoing payments"}</button>}
    </div>
  </div>
    <p className="muted">Pause new payments immediately. To stop a pending payment, cancel it in Outgoing payments.</p>
    <p className="muted">Per payment {controls.limits.per_payment == null ? "unlimited" : displayMoney(controls.limits.per_payment)} ·
      Daily total {controls.limits.daily == null ? "unlimited" : displayMoney(controls.limits.daily)} ·
      {limitCount} recipient {limitCount === 1 ? "limit" : "limits"}</p>
    <Notice error>{error}</Notice>
    {editing && <ControlSettings {...editing} recipients={recipients} onSave={onChange} onClose={() => setEditing(null)} />}
  </Card>;
}

function SafetyReport({ initialPayee, data, onClose, onReported }) {
  const dialog = useRef(null);
  const [payee, setPayee] = useState(initialPayee);
  const [signals, setSignals] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const attempt = useRef(null);
  const recipient = data.recipients.find(item => item.id === payee);
  useEffect(() => { dialog.current.showModal(); }, []);
  async function report(event) {
    event.preventDefault();
    if (busy || !recipient || !signals.length) return;
    const body = { payee, safety_signals: signals };
    const fingerprint = JSON.stringify(body);
    if (attempt.current?.fingerprint !== fingerprint) attempt.current = { fingerprint, key: requestKey() };
    setBusy(true);
    setError("");
    try {
      const result = await api("/api/sender/safety-reports", body, { headers: { "Idempotency-Key": attempt.current.key } });
      onReported({ ...result, recipient });
    } catch (error) {
      setError(error.message);
      setBusy(false);
    }
  }
  return <dialog ref={dialog} className="modal" aria-labelledby="report-title" onClose={onClose}
    onCancel={(event) => { if (busy) event.preventDefault(); }}>
    <Card className="modal-box"><h2 id="report-title">Report a scam concern</h2>
      <form className="payment-safety" onSubmit={report}>
        <fieldset disabled={busy}>
          <legend>Which recipient is involved?</legend>
          <select aria-label="Recipient to report" value={payee} required onChange={event => setPayee(event.target.value)}>
            <option value="">Choose a recipient</option>
            {data.recipients.map(item => <option key={item.id} value={item.id}>{item.name} · {item.address}</option>)}
          </select>
        </fieldset>
        <fieldset disabled={busy}><legend>What happened?</legend>
          {Object.entries(data.safety_options).map(([key, label]) => <label key={key} className="checkbox">
            <input type="checkbox" checked={signals.includes(key)} onChange={event => setSignals(
              event.target.checked ? [...signals, key] : signals.filter(value => value !== key))} /> {label}
          </label>)}
        </fieldset>
        <Notice>This stops all pending payments to {recipient?.name || "this recipient"} and blocks new ones for {data.controls.safety_seconds / 60} minutes.
          Completed payments stay credited. This report stays in the simulator.</Notice>
        <Notice error>{error}</Notice>
        <div className="balance-reset-actions">
          <button type="button" className="quiet" disabled={busy} onClick={() => dialog.current.close()}>Go back</button>
          <button type="submit" className="primary" disabled={busy || !signals.length || !recipient}>
            {busy ? "Reporting…" : "Report and stop payments"}
          </button>
        </div>
      </form>
    </Card>
  </dialog>;
}

const situations = {
  usual: "Usual phone, established account",
  new_device: "Phone never used before",
  new_account: "Recipient account opened 6 days ago",
  reported_account: "Recipient reported by 3 people",
};

function Sender() {
  const { data, error } = useFeed("/api/sender", 900);
  const [pending, setPending] = useState(recoverTransfer);
  const [payee, setPayee] = useState(pending?.payee || "");
  const [amount, setAmount] = useState(pending?.amount || "");
  const [scenario, setScenario] = useState("usual");
  const [scanning, setScanning] = useState(false);
  const [scan, setScan] = useState(null);
  const [errorText, setError] = useState("");
  const [reportTarget, setReportTarget] = useState(null);
  const [reportResult, setReportResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [receipt, setReceipt] = useState("");
  const [submitted, setSubmitted] = useState(null);
  const [review, setReview] = useState(null);
  const confirmationHeading = useRef(null);
  const receiptHeading = useRef(null);
  const inFlight = useRef(false);
  const [retryTarget, setRetryTarget] = useState(null);
  const [retryReceipt, setRetryReceipt] = useState(null);
  const [cancelTarget, setCancelTarget] = useState(null);
  const [cancelledReceipt, setCancelledReceipt] = useState(null);
  const [controlUpdate, setControlUpdate] = useState(null);
  const controls = controlUpdate && controlUpdate.revision > (data?.controls?.revision ?? -1) ? controlUpdate : data?.controls;
  const stops = { ...controls?.safety_stops };
  if (reportResult && reportResult.until * 1000 > Date.now()) stops[reportResult.recipient.id] = reportResult.until;
  function updatePending(draft) {
    rememberTransfer(draft);
    setPending(draft);
  }
  function reviewPayment(event) {
    event.preventDefault();
    if (busy || review || pending || !data || controls?.paused || stops[payee]) return;
    const paise = amountInPaise(amount);
    if (!recipient) return setError("Choose a recipient.");
    if (!paise) return setError("Enter a positive amount with up to two decimal places.");
    if (paise > data.account.available) return setError("This amount exceeds your available balance.");
    setError("");
    setReview({ payee, amount, scenario, scan: scan?.payee === payee ? scan.id : null, safetySignals: [] });
  }
  async function authorizePayment() {
    if (inFlight.current || (!pending && (!review || controls?.paused || !confirmTo || stops[review.payee]))) return;
    inFlight.current = true;
    const draft = pending || { ...review, key: requestKey() };
    updatePending(draft);
    setReportResult(null);
    setBusy(true);
    setError("");
    try {
      const { id } = await api("/api/transfers", {
        payee: draft.payee, amount: amountInPaise(draft.amount), safety_signals: draft.safetySignals,
        scenario: draft.scenario || "usual", ...(draft.scan ? { scan: draft.scan } : {}),
      },
        { headers: { "Idempotency-Key": draft.key } });
      updatePending(null);
      setReview(null);
      setAmount("");
      setScenario("usual");
      setScan(null);
      setSubmitted({ id, amount: amountInPaise(draft.amount), recipient: confirmTo?.name || draft.payee });
      setReceipt(id);
    } catch (error) {
      if ([400, 404, 409, 415].includes(error.status)) {
        updatePending(null);
      }
      setReview(null);
      setError(error.message);
      throw error;
    }
    finally { inFlight.current = false; setBusy(false); }
  }
  const payment = cancelledReceipt?.id === receipt ? cancelledReceipt :
    data?.transfers.find((item) => item.id === receipt) || (retryReceipt?.id === receipt ? retryReceipt : null);
  const recipient = data?.recipients.find((item) => item.id === payee);
  const confirming = pending || review;
  const confirmationOpen = Boolean(confirming);
  useEffect(() => { if (confirmationOpen) confirmationHeading.current?.focus(); }, [confirmationOpen]);
  useEffect(() => { if (receipt) receiptHeading.current?.focus(); }, [receipt]);
  const confirmTo = data?.recipients.find((item) => item.id === confirming?.payee);
  const duplicatePending = !pending && data?.transfers.some((item) => item.payee === payee &&
    item.amount === amountInPaise(amount) && ["screening", "held"].includes(item.status));
  return <div className="sender-workspace"><Intro title="Send money">Choose a recipient, review the amount, then slide to send.</Intro><Notice error>{error}</Notice>
    {reportResult && <Notice>Report recorded for {reportResult.recipient.name}. {reportResult.stopped} pending {reportResult.stopped === 1 ? "payment stopped" : "payments stopped"}.
      No new payment was sent. Check outgoing payments for any earlier credits.</Notice>}
    {scanning && data && <QrCheck api={api} shops={data.shops} demo={data.scenarios?.length > 1} onClose={() => setScanning(false)}
      onPay={(result) => { setPayee(result.payee.id); setScan({ id: result.scan, payee: result.payee.id });
        if (result.amount) setAmount(String(result.amount / 100)); setError(""); setScanning(false); }}
      onDirect={(shop) => { setPayee(shop); setScan(null); setError(""); setScanning(false); }}
      onReport={(id) => { setScanning(false); setReportTarget(id); }} />}
    {reportTarget !== null && data && <SafetyReport initialPayee={reportTarget} data={data}
      onClose={() => setReportTarget(null)} onReported={result => {
        setReportResult(result); setReportTarget(null); setReview(null); setError("");
        if (result.recipient.id === payee) setAmount("");
      }} />}
    <div className="columns payment-layout">
      <Card className="payment-composer">{receipt && !confirmationOpen ?
        <PaymentReceipt key={receipt} payment={payment || (submitted?.id === receipt ? submitted : null)} observed={Boolean(payment)} reference={receipt} heading={receiptHeading}
          onReport={setReportTarget} onCancel={data?.can_cancel ? setCancelTarget : undefined} onNew={() => { setReceipt(""); setError(""); setReportResult(null); }} /> :
        <><div className="panel-title"><h2>New transfer</h2><span className="section-icon" aria-hidden="true">↗</span></div>
        <form onSubmit={reviewPayment}>
        <Stepper theme="light" frame={false} step={confirming ? 2 : 1} disableStepIndicators showFooter={false} width="100%" transition="none">
        <Step title="Payment details"><div className="transfer-form">
        {data?.shops?.length > 0 && <button type="button" className="quiet full-width scan-button" onClick={() => setScanning(true)}>▣ Scan a shop’s QR code</button>}
        {scan && scan.payee === payee && <Notice>QR code checked. The money goes to {recipient?.name}.</Notice>}
        <fieldset className="recipient-options"><legend>Send to</legend>
          {data?.recipients.map((account) => <label key={account.id} className="recipient-option">
            <input type="radio" name="payee" value={account.id} checked={payee === account.id}
              onChange={() => { setPayee(account.id); setScan(null); }} required />
            <span className="recipient-avatar" aria-hidden="true">{account.name[0]}</span>
            <span><strong>{account.name}</strong><small>{account.address}</small></span>
            <span className="recipient-radio" aria-hidden="true" />
          </label>)}
        </fieldset>
        <label htmlFor="amount">Amount</label><div className="amount-field"><span aria-hidden="true">₹</span>
          <input id="amount" value={amount} inputMode="decimal" maxLength={13} placeholder="0.00" aria-describedby="amount-currency" required
            onChange={(event) => setAmount(event.target.value)} /></div>
        <span id="amount-currency" className="visually-hidden">Amount in Indian rupees</span>
        {data?.scenarios?.length > 1 && <details className="demo-situation"><summary>Simulated situation · {situations[scenario]}</summary>
          <label htmlFor="scenario">Evidence the bank will see</label>
          <select id="scenario" value={scenario} onChange={(event) => setScenario(event.target.value)}>
            {data.scenarios.map((name) => <option key={name} value={name}>{situations[name] || name}</option>)}</select>
          <small>For demonstrations only. A real bank would get this from its own systems.</small></details>}
        {duplicatePending && <Notice error>A payment for this amount and recipient is still pending. Check Outgoing payments before sending again.</Notice>}
        {data?.can_cancel && <button type="button" className="quiet payment-safety" onClick={() => setReportTarget(payee)}>
          Worried this might be a scam? Report without paying
        </button>}
        {stops[payee] && <Notice error>Payments to {recipient?.name} are paused after a safety report. Time left {timeLeft(stops[payee])}.</Notice>}
        {controls?.paused && <Notice error>New outgoing payments are paused. See Payment controls.</Notice>}
        <button className="primary full-width" disabled={!data || controls?.paused || !!stops[payee]}>Review payment <span aria-hidden="true">→</span></button>
        </div></Step>
        <Step title="Confirm transfer">{confirming && <div className="payment-confirm">
          <div className="confirm-beneficiary"><span className="recipient-avatar" aria-hidden="true">{confirmTo?.name[0] || "₹"}</span><span>To <strong>{confirmTo?.name || confirming.payee}</strong>
            <small>{confirmTo?.address}</small></span></div>
          <strong className="confirm-amount" ref={confirmationHeading} tabIndex={-1}>{displayMoney(amountInPaise(confirming.amount))}</strong>
          <p className="payment-from">From your demo balance</p>
          {stops[confirming.payee] && <Notice error>A safety report has paused payments to this recipient.</Notice>}
          {pending && !review ? <div className="recover-payment">
            <Notice>The original request will be checked before any new debit.</Notice>
            <button type="button" className="primary" disabled={busy} onClick={() => authorizePayment().catch(() => {})}>Recover submission</button>
          </div> : <><PaymentSlider onConfirm={authorizePayment} disabled={busy || controls?.paused || !confirmTo || !!stops[confirming.payee]}
            label="Slide to pay" />
          <button type="button" className="text-action edit-payment" disabled={busy} onClick={() => { setReview(null); setError(""); }}>Edit payment</button></>}
        </div>}</Step>
        </Stepper>
      </form><Notice error>{errorText}</Notice></>}</Card>
      <div className="payment-side"><Wallet title="Available balance" amount={data?.account.available} reserved={data?.account.reserved} />
      {controls && <PaymentControls controls={controls} recipients={data.recipients} onChange={setControlUpdate} />}</div>
    </div>
    <Card className="timeline"><h2>Outgoing payments</h2>
      <Transfers items={data?.transfers || []} references stops={stops} onReport={setReportTarget}
        onCancel={data?.can_cancel ? setCancelTarget : undefined}
        onRetry={data?.retries_enabled && !controls?.paused ? setRetryTarget : undefined} pendingRetryOf={retryReceipt?.retry_of} /></Card>
    {cancelTarget && <CancelPayment payment={cancelTarget} onClose={() => setCancelTarget(null)} onCancelled={(item) => {
      setCancelledReceipt({ ...item, status: "cancelled", cancelled_by: "sender" });
      setReceipt(item.id);
    }} />}
    {retryTarget && <RetryPayment payment={retryTarget} onClose={() => setRetryTarget(null)}
      onSubmitted={(result) => { setReportResult(null); setRetryReceipt(result); setReceipt(result.id); setRetryTarget(null); }} />}</div>;
}

function PaymentSlider({ onConfirm, disabled, label }) {
  const frame = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const node = frame.current;
    const resize = () => setWidth(Math.floor(node.clientWidth));
    const observer = new ResizeObserver(resize);
    observer.observe(node);
    resize();
    return () => observer.disconnect();
  }, []);
  return <div ref={frame} className="payment-slider">
    {width > 0 && <SlideCommit width={width} height={58} radius={29} returnBounce={.14} landingDip={0}
      trackColor="#143c33" handleColor="#fbf8ec" successColor="#b6d2b5" dangerColor="#ffb0a2"
      label={label} doneLabel="Submitted" errorLabel="Check payment status" disabled={disabled} onConfirm={onConfirm} />}
    <span id="pay-slide-instructions" className="visually-hidden">Drag to the end and release. On a keyboard, press End and then Enter, or use the confirm button below.</span>
    <details className="payment-alternative"><summary>Use a button instead</summary>
      <button type="button" className="quiet" disabled={disabled} onClick={() => onConfirm().catch(() => {})}>Confirm payment</button>
    </details>
  </div>;
}

function PaymentReceipt({ payment, observed, reference, heading, onCancel, onNew, onReport }) {
  const input = useRef(null);
  const [copied, setCopied] = useState(false);
  const status = observed ? paymentStatus(payment) : "screening";
  const posted = observed && payment.status === "settled";
  const pending = !observed || isPendingPayment(payment);
  return <div className={`payment-receipt receipt-${posted ? "posted" : pending ? "pending" : "returned"}`}>
    <div className="receipt-state" role="status">
      <span className="receipt-symbol" aria-hidden="true">{posted ? "✓" : pending ? "…" : "↶"}</span>
      <h2 tabIndex={-1} ref={heading}>{posted ? "Payment credited" : pending ? "Payment in progress" : "Funds returned"}</h2>
      {payment && <p><strong>{displayMoney(payment.amount)}</strong> to {payment.recipient}</p>}
      <Badge status={status} />
      <p>{posted ? "Receiver credit posted." : pending ? "The receiver has no credit yet." : "The reservation is back in your available balance."}</p>
    </div>
    <div className="receipt-copy"><label htmlFor="new-payment-reference">Payment reference</label>
      <input id="new-payment-reference" type="text" readOnly value={reference} ref={input} onFocus={(event) => event.target.select()} />
      <button type="button" className="quiet" onClick={async () => {
        try { await navigator.clipboard.writeText(reference); setCopied(true); }
        catch { input.current.focus(); input.current.select(); }
      }}>{copied ? "Copied" : "Copy"}</button>
    </div>
    {onCancel && observed && isPendingPayment(payment) && <div className="pending-payment"><PendingPayment payment={payment} onCancel={onCancel} onReport={onReport} /></div>}
    {!posted && !pending && <Notice>{returnReasons[payment.return_reason]}</Notice>}
    <button type="button" className="quiet" onClick={onNew}>New payment</button>
  </div>;
}

function Wallet({ title, amount, reserved }) {
  return <Card dark className="wallet-card"><div className="wallet-heading"><h2>{title}</h2><span aria-hidden="true">₹</span></div>
    <strong className="wallet-amount">{displayMoney(amount)}</strong>
    {reserved !== undefined && <div className="wallet-reserved"><span>Reserved for pending payments</span><strong>{displayMoney(reserved)}</strong></div>}
    <span className="wallet-rings" aria-hidden="true" />
  </Card>;
}

function ReceiptLookup({ onReceipt }) {
  const [reference, setReference] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState(null);
  async function check(event) {
    event.preventDefault();
    setReceipt(null);
    setError("");
    const value = reference.trim();
    if (!/^[a-f0-9]{32}$/i.test(value)) {
      setError("Enter the 32-character payment reference from this workspace.");
      return;
    }
    setBusy(true);
    try {
      const result = await api("/api/receiver/receipt/" + value);
      setReceipt(result);
      onReceipt(result);
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  const credited = receipt?.credit_status === "credited";
  return <Card className="verify-card"><div className="panel-title"><h2>Verify a payment</h2><span className="section-icon" aria-hidden="true">✓</span></div>
    <p>Check the sender’s reference against your own ledger before accepting a payment.</p>
    <form className="receipt-lookup" onSubmit={check}>
      <label htmlFor="receiver-reference">Payment reference</label>
      <input id="receiver-reference" type="text" value={reference} disabled={busy} autoCapitalize="none" spellCheck={false}
        onChange={(event) => { setReference(event.target.value); setError(""); setReceipt(null); }} required />
      <button type="submit" className="quiet" disabled={busy}>{busy ? "Checking…" : "Check payment"}</button>
    </form>
    <Notice error>{error}</Notice>
    {receipt && <div className={`credit-result credit-${receipt.credit_status}`} role="status"><strong>
      {credited ? "Credit verified" : receipt.credit_status === "pending" ? "Awaiting credit" :
        receipt.credit_status === "unverified" ? "Review required" : "No credit posted"}</strong><span>
      {credited ? `${displayMoney(receipt.amount)} credited to this account.` :
        receipt.credit_status === "pending" ? "Check again before accepting the payment." :
          receipt.credit_status === "unverified" ? "Ask Bank operations to reconcile the ledger." :
            "The transfer did not credit this account."}</span></div>}
  </Card>;
}

function Receiver({ user }) {
  const { data, error } = useFeed("/api/receiver", 900);
  const account = data?.account?.id === user.account ? data.account : null;
  const [notice, setNotice] = useState("");
  const [checkedCredit, setCheckedCredit] = useState(null);
  const received = account ? data.transfers.map((item) =>
    item.id === checkedCredit?.id && checkedCredit.credit_status === "credited" && isPendingPayment(item) ?
      { ...item, status: "settled" } : item) : [];
  useEffect(() => { if (data && !account) location.reload(); }, [data, account]);
  return <><Intro title="Receive payments">See what reached your account and verify a sender’s reference.</Intro><Notice error>{error}</Notice>
    <div className="columns payment-layout">
    <div className="payment-side">
    {account && data.shop && <Card><ShopCode key={account.id} api={api} shop={data.shop} account={account} demo={data.demo} payments={data.transfers}
      offline={Boolean(error)} rupees={displayMoney} clock={timestamp} /></Card>}
    <Card className="receiver-profile"><div className="profile-identity"><span className="section-icon" aria-hidden="true">↙</span>
      <div><h2>{account?.name || user.name}</h2><p className="profile-address">{account?.address || "Loading…"}</p></div></div>
      <button className="quiet" disabled={!account} onClick={async () => {
        try { await navigator.clipboard.writeText(account.address); setNotice("UPI ID copied."); }
        catch { setNotice(account.address); }
      }}>Copy UPI ID</button><Notice>{notice}</Notice></Card>
    <Wallet title="Credited balance" amount={account?.available} />
    {account && <ReceiptLookup key={account.id} onReceipt={setCheckedCredit} />}</div>
    <Card className="timeline incoming-card"><h2>Incoming payments</h2><Transfers items={received} incoming references /></Card></div>
    </>;
}

function AgentFlow({ payment, turns = [], agents = [], onReview, showStages = true }) {
  if (payment?.policy_version === "sender-confirmed-retry-v1") return <p>Historical retry credited after sender confirmation.</p>;
  if (payment && !payment.phase) return <p>This is a historical payment from before agent orchestration.</p>;
  const live = ["screening", "held"].includes(payment?.status);
  const reviewers = agents.filter((agent) => agent.id !== "laya");
  const reviews = new Map(turns.filter((turn) => turn.stage === "review").map((turn) => [turn.agent, turn]));
  const nextGroup = reviewers.find((agent) => !reviews.has(agent.id))?.review_group;
  const panelComplete = reviewers.length > 0 && reviewers.every((agent) => reviews.has(agent.id));
  const screening = turns.find((turn) => turn.stage === "screen");
  const final = turns.findLast((turn) => turn.stage === "final");
  const skipped = screening?.assessment?.model_skipped;
  const returned = screening?.decision === "reverse" || final?.agent === "system";
  const waitingForDecision = payment?.status === "held" && panelComplete && !final;
  const cleared = screening?.decision === "clear";
  return <>{showStages && <ol className="automation-flow" aria-label="Payment and agent flow">
    {[
      [skipped ? "Admission checks" : screening && isPreviousDecision(screening) ? "Hosted agent screens" : "Laya screens",
        skipped ? "No model call" : "Sender and recipient history", payment?.status === "screening" ? "active" : screening ? "done" : ""],
      ["Agent review", !live && !reviews.size ? "Skipped" : reviewers.length ? `${reviews.size} of ${reviewers.length} assessments` : "Three specialists, two advocates, one coordinator",
        !live && !reviews.size ? "skipped" : panelComplete || final ? "done" : payment?.status === "held" && !waitingForDecision ? "active" : ""],
      [payment?.cancelled_by ? "Sender cancelled" : "Final decision", payment?.cancelled_by ? "Sender stopped the payment" :
        returned ? "Policy returned the funds" : cleared ? "Payment cleared" : final && isPreviousDecision(final) ? "Hosted agent weighs the evidence" : "Laya weighs the panel evidence",
        waitingForDecision ? "active" : final || cleared || returned ? "done" : ""],
      ["Ledger", payment?.release_after ? "Cancellation window open" : payment?.status === "settled" ? "Receiver credited" :
        payment && !live ? "Reservation returned" : "Waiting to post the outcome",
        payment?.release_after ? "active" : payment && !live ? "done" : ""],
    ].map(([name, detail, state], index) => <li className={state} key={name}>
      <span className="automation-dot" aria-hidden="true">{state === "done" ? "✓" : index + 1}</span><strong>{name}</strong><small>{detail}</small>
    </li>)}
  </ol>}
  {payment?.considered_hold && reviewers.length > 0 && <ol className="review-flow" aria-label="Reviewer handoffs">
    {reviewers.map((agent, index) => {
      const turn = reviews.get(agent.id);
      const next = !turn && live && !final &&
        (nextGroup === undefined ? index === reviews.size : agent.review_group === nextGroup);
      const label = <><span className="review-dot" aria-hidden="true" /><span><strong>{agent.name}</strong>
          <small>{turn?.decision === "settle" ? "Release" : turn?.decision === "reverse" ? "Return funds" :
            turn?.decision === "uncertain" ? "Uncertain" : turn?.decision === "unavailable" ? "Unavailable" : next ? "Reviewing" : live ? "Waiting" : "Skipped"}</small></span></>;
      return <li key={agent.id} className={turn ? `review-${turn.decision}` : next ? "review-active" : ""}>
        {turn && onReview ? <button type="button" onClick={() => onReview(turn.sequence)} aria-label={`Read ${agent.name} assessment`}>{label}</button> :
          <div>{label}</div>}</li>;
    })}
  </ol>}</>;
}

function openBotLink(base, agent = "fraud-investigator") {
  if (!base) return "";
  const url = new URL("/channel/new", base);
  url.searchParams.set("agent", agent);
  return url.href;
}

function AmountComparison({ detail, flagged }) {
  const history = detail?.sender_history;
  if (!history) return null;
  const typical = history.recipient_median_paise ?? history.median_paise;
  const ceiling = Math.max(typical || 0, detail.amount);
  return <section className="amount-comparison" aria-labelledby="amount-comparison-title">
    <div className="comparison-heading"><h3 id="amount-comparison-title">Amount in context</h3>
      {typical > 0 && <span>{(detail.amount / typical).toLocaleString("en-IN", { maximumFractionDigits: 1 })}× usual</span>}</div>
    <EvidenceBar label="This payment" value={detail.amount} max={ceiling} amount highlight={flagged} />
    {typical > 0 ? <EvidenceBar label={history.recipient_median_paise != null ? "Usual to this recipient" : "Sender’s usual payment"}
      value={typical} max={ceiling} amount /> : <p className="muted">There is no settled amount history to compare.</p>}
    {history.recent_payments_10m != null && <p className="comparison-footnote">
      {history.recent_payments_10m} earlier {history.recent_payments_10m === 1 ? "payment" : "payments"} in 10 min
      {history.recent_amount_paise_10m > 0 && ` · ${displayMoney(history.recent_amount_paise_10m)} total`}</p>}
  </section>;
}

function ScreeningRisk({ risk }) {
  if (!risk) return null;
  const reason = {
    amount: "The amount is outside the model’s training range.",
    history: "There is too little payment history to estimate risk.",
    unfamiliar: "Too few training cases had similar payment activity. The usual payment checks still apply.",
    safety: "A sender safety report takes precedence.",
    abstained: "Laya abstained from scoring this payment.",
    model: "No matching risk model is available.",
  }[risk.unavailable];
  if (risk.target !== "synthetic_risk" || !Number.isFinite(risk.probability)) {
    return risk.unavailable ? <p className="comparison-footnote">Risk estimate unavailable. {reason || "Payment evidence is incomplete."}</p> : null;
  }
  const percent = risk.probability * 100;
  const label = percent < 1 ? "<1%" : percent > 99 ? ">99%" : Math.round(percent) + "%";
  return <section className="decision-summary screening-risk" aria-label="Synthetic risk estimate">
    <div className="comparison-heading"><strong>Simulated risk estimate</strong><span className="shadow-marker">Advisory</span></div>
    <div className="risk-score"><strong>{label}</strong><span>Estimated chance of a risky label in this simulation</span></div>
    <small>Based on payment history and recipient activity. This score cannot release or hold funds.</small>
    <details><summary>How to read this score</summary>
      <p>The training data contains many deliberately risky examples. This percentage applies to the simulation only. Laya’s choice confidence describes how strongly it prefers an action.</p>
      {risk.version?.startsWith("synthetic-risk-v2-") && <p>The estimate uses payment activity independently of Laya’s confidence. During a busy session it compares average payment size before and after including this transfer. It appears only when at least five training cases have similar activity.</p>}
      <code>{risk.version}</code>
    </details>
  </section>;
}

function ContextEvidence({ context }) {
  if (!context) return null;
  const { device, recipient_account: account } = context;
  const reports = account.scam_reports_90d;
  return <div className="decision-summary context-evidence"><strong>Device and recipient account</strong>
    <p>{device.recognised ? `Sender's device recognised for ${device.first_seen_days_ago} days.` : "The sender has not used this device before."}</p>
    <p>Recipient account opened {account.age_days} days ago. {reports ? `${reports} scam ${reports === 1 ? "report" : "reports"}` : "No scam reports"} in 90 days.</p>
    {account.shops_confirming_swapped_qr > 0 && <p><strong>Its QR code was found in place of the genuine one at {account.shops_confirming_swapped_qr} {account.shops_confirming_swapped_qr === 1 ? "shop" : "shops"}.</strong></p>}
    <small>Simulated evidence. No bank or device service was contacted.</small></div>;
}

function CaseEvidence({ detail }) {
  if (!detail) return null;
  const screen = detail.turns.find((turn) => turn.stage === "screen");
  const reviewTurns = detail.turns.filter((turn) => turn.stage === "review");
  const agree = reviewTurns.filter((turn) => turn.decision === "settle").length;
  const last = detail.turns.findLast((turn) => turn.stage === "final");
  const traffic = detail.recipient_activity;
  const priorWindows = traffic?.same_half_hour_previous_7_days;
  const reasons = [...(screen?.assessment?.risk_reasons || []), ...(screen?.assessment?.context_concerns || [])];
  return <div className="case-evidence">
    <ScreeningRisk risk={screen?.assessment?.risk} />
    <ContextEvidence context={detail.context} />
    {priorWindows && <div className="decision-summary">
      <strong>Recipient traffic at the same time of day</strong>
      <p>{traffic.distinct_senders_30m} distinct senders in the last 30 minutes, out of {traffic.distinct_senders} in 24 hours.</p>
      <p>Previous seven days, starting yesterday — {priorWindows.join(" · ")}</p>
      <small>Each count covers the same 30 minutes. Zero means no activity was recorded. A recurring rush alone cannot verify this payment.</small>
    </div>}
    {reasons.length > 0 && <div className="decision-reasons"><strong>{screen.decision === "hold" ? "Why it was held" : "Why it stopped"}</strong>
      <ul>{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul></div>}
    {(screen || last) && <div className="decision-summary">
      <strong>{last ? "Recorded decision" : "Screening result"}</strong>
      <p>{(last || screen).summary}</p>
      {reviewTurns.length > 0 && <small>{agree} of {reviewTurns.length} recorded assessments support release. Release requires all six assessments, the coordinator’s support and fewer than two specialist objections. The panel may clear a rule warning up to ₹20,000. Laya’s final choice is advisory.</small>}
    </div>}
    <ShadowCase screen={screen} awaiting={isPendingPayment(detail) && !screen} />
    {detail.journal?.length > 0 && <details className="posting-details"><summary>Ledger postings · {detail.journal.length}</summary>
      <ol>{detail.journal.map((entry, index) => <li key={index}><span>{entry.party} · {entry.bucket}</span>
        <strong>{entry.delta_paise > 0 ? "+" : "−"}{displayMoney(Math.abs(entry.delta_paise))}</strong></li>)}</ol>
    </details>}
  </div>;
}

function EvidenceBar({ label, value, max, amount = false, highlight = false }) {
  return <div className={`evidence-bar ${highlight ? "evidence-bar-flag" : ""}`}>
    <div><span>{label}</span><strong>{amount ? displayMoney(value) : value}</strong></div>
    <div className="evidence-bar-track" aria-hidden="true"><i style={{ width: `${max > 0 ? 100 * value / max : 0}%` }} /></div>
  </div>;
}

function ShadowSummary() {
  const { data, error } = useFeed("/api/bank/shadow", 5500);
  return <Card className="shadow-overview">
    <div className="panel-title"><h2>Shadow scoring</h2><span className="shadow-marker">Read-only</span></div>
    <p className="muted">Compare the active policy with a fixed 70% confidence rule on the same model result.</p>
    {error ? <Notice error>{error}</Notice> : !data ? <p className="muted">Loading the comparison.</p> : data.scored > 0 ? <>
      <EvidenceBar label="Active holds" value={data.active_holds} max={data.scored} />
      <EvidenceBar label="Shadow holds" value={data.shadow_holds} max={data.scored} />
      <p className="comparison-footnote">{data.differences} differences across {data.scored} scored payments.</p>
    </> : <p className="shadow-empty">New screened payments will populate this comparison.</p>}
    <p className="comparison-footnote">Latest {data?.window || 100} screenings</p>
  </Card>;
}

function ShadowCase({ screen, awaiting }) {
  const shadow = screen?.assessment?.shadow;
  return <section className="shadow-case" aria-labelledby="shadow-case-title">
    <div className="comparison-heading"><h3 id="shadow-case-title">Shadow comparison</h3><span className="shadow-marker">Read-only</span></div>
    {shadow ? <><dl className="shadow-results">
      <div><dt>Active screening</dt><dd data-result={screen.decision}>{screen.decision === "clear" ? "Clear" : "Hold"}</dd></div>
      <div><dt>Shadow recommendation</dt><dd data-result={shadow.decision}>{shadow.decision === "clear" ? "Would clear" : "Would hold"}</dd></div>
    </dl><p>{(shadow.clear_probability * 100).toFixed(1)}% model confidence for clear. The shadow rule requires
      {" "}{(shadow.minimum_to_clear * 100).toFixed(0)}% and a clean safety check. The active decision controls the ledger.</p></> :
      <p>{awaiting ? "The comparison will appear after screening." : "There is no recorded shadow score for this payment."}</p>}
  </section>;
}

function PaymentJourney({ payment, detail }) {
  const current = detail || payment;
  const screen = detail?.turns.find((turn) => turn.stage === "screen");
  const pending = isPendingPayment(current);
  const posted = current.status === "settled";
  const reserved = detail?.journal?.some((entry) => entry.operation === "reserve");
  const status = pending ? "Reserved" : posted ? "Receiver credited" : "Returned to sender";
  const reasons = screen?.assessment?.risk_reasons || [];
  const stages = [
    ["₹", "Funds reserved", reserved ? "Set aside in the sender’s account." : detail ? "No reservation was recorded." : "Checking the reservation.",
      reserved ? "done" : "idle", current.created_at],
    ["◎", "Payment screened", screen?.decision === "hold" ? "Flagged for review." : screen?.decision === "clear" ? "Cleared to post." :
      screen?.decision === "reverse" ? "Screening returned the reservation." : screen ? "Screening could not make a decision." :
        pending ? "Checking the payment." : "Screening record unavailable.",
      screen ? "done" : pending ? "active" : "idle", screen?.created_at],
    [posted ? "✓" : pending ? "…" : "↶", posted ? "Credit posted" : pending ? "Awaiting outcome" : "Funds returned",
      posted ? "Receiver credit is on the ledger." : pending ? "The receiver has no credit yet." : "The receiver received no credit.",
      posted ? "done" : pending ? "active" : "returned", current.resolved_at],
  ];
  return <section className="payment-journey" aria-labelledby="payment-journey-heading">
    <div className="journey-header"><div><h2 id="payment-journey-heading">Payment journey</h2><p>{current.recipient}</p></div>
      <Badge status={paymentStatus(current)} /></div>
    <div className={`journey-outcome ${pending ? "outcome-pending" : posted ? "outcome-posted" : "outcome-returned"}`}>
      <div><span>{status}</span><strong>{displayMoney(current.amount)}</strong></div>
      <span>{current.resolved_at ? activityTime.format(current.resolved_at * 1000) : "Settlement pending"}</span>
    </div>
    {reasons.length > 0 && <p className="journey-flag"><span aria-hidden="true">⚑</span><span>{reasons[0]}</span></p>}
    <ol className="journey-stages">{stages.map(([icon, title, text, state, date]) => <li key={title} data-state={state}>
      <span className="journey-icon" aria-hidden="true">{icon}</span><strong>{title}</strong>
      <span>{text}</span>{date && <small>{timestamp(date)}</small>}
    </li>)}</ol>
    <AmountComparison detail={detail} flagged={reasons.length > 0} />
  </section>;
}

function Conversation({ payment, detail, agents, openbot, focusedTurn, onReview }) {
  const [copied, setCopied] = useState(false);
  const thread = useRef(null);
  const follow = useRef(true);
  useEffect(() => setCopied(false), [payment.id]);
  useEffect(() => {
    if (follow.current && thread.current) thread.current.scrollTop = thread.current.scrollHeight;
  }, [detail?.turns.length]);
  useEffect(() => {
    if (focusedTurn === null) return;
    const message = document.getElementById("agent-turn-" + focusedTurn);
    if (!message) return;
    follow.current = false;
    message.focus({ preventScroll: true });
    message.scrollIntoView({ block: "center" });
  }, [focusedTurn]);
  const actor = (turn) => isPreviousDecision(turn) ? "Previous decision agent" :
    agents.find((agent) => agent.id === turn.agent)?.name ||
      ({ system: "Ledger protection", sender: turn.decision === "reverse" ? "Sender cancellation" : "Sender confirmation" })[turn.agent] || "Recorded agent";
  const previousFinal = detail?.turns.some((turn) => turn.stage === "final" && isPreviousDecision(turn));
  const prompt = `Watch ${payment.id}`;
  return <Card className="conversation-card">
    <div className="panel-title"><h2>Decision evidence</h2>
    <details className="receipt-reference case-reference"><summary>Payment reference</summary>
      <input aria-label="Case payment reference" value={payment.id} readOnly onFocus={(event) => event.target.select()} /></details>
    </div>
    <CaseEvidence detail={detail} />
    {payment.safety_review?.length > 0 && <div className="inline-notice notice-error"><strong>Sender safety review</strong>
      <ul>{payment.safety_review.map((reason) => <li key={reason}>{reason}</li>)}</ul></div>}
    {payment.release_after && <Notice>Review supports release. The payment can post at {timestamp(payment.release_after)} if it stays pending.</Notice>}
    {payment.retry_of && <p className="inline-notice">Sender-confirmed retry. <a href={"/bank?case=" + payment.retry_of}>View original reversal</a></p>}
    {payment.retry_id && <p className="inline-notice">The sender retried this payment. <a href={"/bank?case=" + payment.retry_id}>View retry status</a></p>}
    {(detail || payment).considered_hold && <section className="review-team"><h3>Review team</h3>
      <p>Open an assessment to see what the reviewer found and which model supplied it.</p>
      <AgentFlow payment={detail || payment} turns={detail?.turns} agents={agents} onReview={onReview} showStages={false} />
    </section>}
    {openbot && <div className="openbot-actions">
      <a className="quiet link-button" target="_blank" rel="noopener" href={openBotLink(openbot)}>Watch in OpenBot ↗</a>
      <button className="quiet" onClick={async () => {
        try { await navigator.clipboard.writeText(prompt); setCopied(true); }
        catch { document.getElementById("watch-prompt").select(); }
      }}>{copied ? "Copied" : "Copy watch prompt"}</button>
      <input id="watch-prompt" aria-label="OpenBot watch prompt" readOnly value={prompt} onFocus={(event) => event.target.select()} />
    </div>}
    {detail?.turns.length > 0 && <h3 className="thread-title">Agent messages</h3>}
    <ol ref={thread} className="agent-thread" aria-label="Agent messages" tabIndex={detail?.turns.length ? 0 : undefined} onScroll={(event) => {
      const box = event.currentTarget;
      follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < 90;
    }}>{detail?.turns.map((turn) => <li key={turn.sequence} id={"agent-turn-" + turn.sequence} tabIndex={-1}
      className={focusedTurn === turn.sequence ? "thread-selected" : undefined}>
      <span className="thread-avatar" aria-hidden="true">{actor(turn).slice(0, 1)}</span><div>
        <div className="thread-meta"><strong>{actor(turn)} → {previousFinal && turn.audience === "Laya" ? "Previous decision agent" : turn.audience}</strong><small>{timestamp(turn.created_at)}</small></div>
        {turn.model && <code>{turn.model}</code>}<p><strong className="turn-decision">{turn.stage === "review" ? "Advisory · " : ""}{turn.decision}</strong> · {turn.summary}</p>
        {turn.assessment?.checkpoint_revision && <small className="fallback-label">
          Checkpoint <code title={turn.assessment.checkpoint_revision}>{turn.assessment.checkpoint_revision.slice(0, 12)}</code> · Model choices
          {Object.entries(turn.assessment.probabilities || {}).map(([choice, probability]) =>
            <span key={choice}> · {choice} {(probability * 100).toFixed(1)}%</span>)}
        </small>}
      </div></li>)}</ol>
    {detail && !detail.turns.length && <p className="muted">{payment.phase ? "Waiting for Laya’s assessment." : payment.review_note || "This payment predates the agent conversation."}</p>}
    {detail?.review_note && !detail.turns.length && <p className="inline-notice">{detail.review_note}</p>}
  </Card>;
}

function SenderBalance({ account, reset }) {
  const dialog = useRef(null);
  const [confirmedBalance, setConfirmedBalance] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  if (!account || !reset) return null;
  const blocked = account.reserved > 0;
  const atTarget = account.available === reset.target;
  async function restore(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await api("/api/bank/reset-sender-balance", { expected_available: confirmedBalance });
      setMessage(result.changed ? `Sender balance reset to ${displayMoney(result.available)}.` : "The balance was already at the starting amount.");
      dialog.current.close();
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <Card className="sender-balance-card">
    <div className="sender-balance-row"><div><h2>Sender demo balance</h2>
      <p><strong>{displayMoney(account.available)} available</strong> · {displayMoney(account.reserved)} reserved</p></div>
      <button type="button" className="quiet" disabled={busy || blocked || atTarget} onClick={() => {
        setConfirmedBalance(account.available);
        setError("");
        setMessage("");
        dialog.current.showModal();
      }}>Reset sender balance</button>
    </div>
    {blocked ? <p className="muted">Wait for reserved payments to finish before resetting.</p> :
      atTarget && !message ? <p className="muted">The sender is at the starting balance.</p> : null}
    {reset.last && <p className="muted">Last reset: {displayMoney(reset.last.previous_available)} → {displayMoney(reset.last.available)} · {new Date(reset.last.created_at * 1000).toLocaleString("en-IN")} · {reset.last.actor}</p>}
    <Notice>{message}</Notice>
    <dialog ref={dialog} className="modal" aria-labelledby="reset-title" onCancel={(event) => { if (busy) event.preventDefault(); }}>
      <Card className="modal-box"><div className="modal-heading"><h2 id="reset-title">Reset sender balance?</h2></div>
        <p>Set the available demo balance from {confirmedBalance === null ? "—" : displayMoney(confirmedBalance)} to {displayMoney(reset.target)}. Receiver balances and payment history stay the same.</p>
        <form className="balance-reset-actions" onSubmit={restore}>
          <button type="button" className="quiet" autoFocus disabled={busy} onClick={() => dialog.current.close()}>Cancel</button>
          <button type="submit" className="primary" disabled={busy}>{busy ? "Resetting…" : "Confirm balance reset"}</button>
        </form><Notice error>{error}</Notice>
      </Card>
    </dialog>
  </Card>;
}

function LedgerOperations() {
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function checkLedger() {
    setBusy(true);
    setError("");
    setResult(null);
    try {
      setResult(await api("/api/bank/operations"));
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }
  return <Card className="sender-balance-card"><div className="sender-balance-row">
    <div><h2>Ledger reconciliation</h2><p>Check account balances against journal entries and pending reservations.</p></div>
    <button type="button" className="quiet" onClick={checkLedger} disabled={busy}>{busy ? "Checking…" : "Check ledger"}</button>
  </div><Notice error>{error}</Notice>
    {result && <><Notice error={!result.ledger.balanced}>{result.ledger.balanced ? "Ledger reconciled." :
      `${result.ledger.account_mismatches} account mismatches · ${result.ledger.invalid_journal_pairs} invalid journal pairs · ${result.ledger.posting_mismatches} incorrect or missing postings · ${result.ledger.state_mismatches} payment state mismatches`}</Notice>
      <p>{result.queue.pending}/{result.queue.capacity} payment slots in use · {displayMoney(result.ledger.reserved_paise)} reserved
        {result.queue.pending > 0 && ` · Oldest pending payment ${result.queue.oldest_seconds}s`}</p></>}
  </Card>;
}

function Bank() {
  const [selected, setSelected] = useState(/^[a-f0-9]{32}$/i.test(parameters.get("case") || "") ? parameters.get("case").toLowerCase() : "");
  const { data, error } = useFeed(selected ? "/api/bank?case=" + selected : "/api/bank", 950, true);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [focusedTurn, setFocusedTurn] = useState(null);
  const providerHealth = data?.provider_health;
  const providerStatus = Object.fromEntries((providerHealth?.agents || []).map((entry) => [entry.agent, entry]));
  const switches = providerHealth?.events || [];
  const latestSwitch = switches[0];
  const agentLabel = (id) => data?.agents?.find((agent) => agent.id === id)?.name || id;
  const transfers = data?.transfers || [];
  const payment = transfers.find((item) => item.id === selected) || transfers[0];
  const { data: detail, error: detailError } = useFeed(payment ? "/api/bank/case/" + payment.id : null, 750);
  const shown = transfers.filter((item) => (filter === "all" ||
    (filter === "active" ? isPendingPayment(item) : filter === "cancelled" ? ["cancelled", "expired"].includes(item.status) : item.status === filter)) &&
    `${item.recipient} ${item.id} ${item.amount / 100}`.toLowerCase().includes(search.trim().toLowerCase()));
  function choose(id) { setFocusedTurn(null); setSelected(id); history.replaceState(null, "", "/bank?case=" + id); }
  return <div className="bank-workspace"><Intro title="Bank operations" action={<div className="bank-page-actions">
    <span className="feed-status" data-state={error ? "error" : data ? "live" : "connecting"}>
      <i aria-hidden="true" />{error ? "Feed interrupted" : data ? "Live feed" : "Connecting"}</span>
    {data?.openbot && <a className="quiet link-button" href={data.openbot} target="_blank" rel="noopener noreferrer">Open OpenBot ↗</a>}
  </div>}>
    Track where funds are, what the bank decided, and why.</Intro>
    <Notice error>{error || detailError}</Notice>
    {latestSwitch && <div className="provider-notice" role="status">
      <strong>Provider change · {agentLabel(latestSwitch.agent)}</strong>
      <span>{latestSwitch.previous ? `${latestSwitch.previous.model} (${latestSwitch.previous.credential})` : "Previous model"} → {latestSwitch.current ? `${latestSwitch.current.model} (${latestSwitch.current.credential})` : "No available credential"}</span>
      <small>{latestSwitch.reason} · {timestamp(latestSwitch.at)}</small>
    </div>}
    <dl className="bank-overview" aria-label="Recent payment counts">{[["Screening", "screening"], ["Under review", "held"], ["Credited", "settled"], ["Returned", "cancelled"]]
      .map(([label, value]) => <div key={value}><dt>{label}</dt><dd>{data ? transfers.filter((item) => item.status === value ||
        (value === "cancelled" && item.status === "expired")).length : "—"}</dd></div>)}</dl>
    <div className="case-workbench">
      <div className="case-sidebar">
      <Card className="case-queue" id="transfer-queue"><div className="panel-title"><h2>Transfer queue</h2><span className="count">{shown.length}</span></div>
        <input type="search" aria-label="Find a transfer" placeholder="Search recipient, amount, or case ID" value={search}
          onChange={(event) => setSearch(event.target.value)} />
        <div className="queue-filters" aria-label="Filter transfers">{[["all", "All"], ["active", "In progress"], ["settled", "Settled"], ["cancelled", "Reversed"]]
          .map(([value, label]) => <button key={value} aria-pressed={filter === value} onClick={() => setFilter(value)}>{label}</button>)}</div>
        <Transfers items={shown} current={payment?.id} choose={choose} empty="No transfers match this view." /></Card>
      <ShadowSummary /></div>
      <div className="case-main">{payment ? <><PaymentJourney payment={payment} detail={detail} />
        <Conversation key={payment.id} payment={payment} detail={detail} agents={data.agents} openbot={data.openbot}
          focusedTurn={focusedTurn} onReview={setFocusedTurn} /></> :
        <Card><h2>Payment journey</h2><p className="muted">Select a transfer when it arrives.</p></Card>}</div>
    </div><div className="bank-tools"><LedgerOperations />
      <SenderBalance account={data?.accounts.find((account) => account.id === "demo-payer")} reset={data?.sender_balance_reset} /></div>
    {data?.sender_controls?.last_change && <Notice>Sender Stop Switch {data.sender_controls.paused ? "on" : "off"}. Last changed at {timestamp(data.sender_controls.last_change.created_at)}.</Notice>}
    <details className="panel timeline agent-roster"><summary>Agents and models</summary>
      <p className="roster-intro">Model assignments are loaded from the running monitor. Laya makes local decisions. Hosted reviewers provide evidence-based recommendations.</p>
      <ol className="roster">{data?.agents?.map((agent) => <li key={agent.id}>
        <div className="roster-heading"><strong>{agent.name}</strong>
          <span>{agent.id === "laya" ? "Local decision engine" : agent.provider ? `${agent.provider} reviewer` : "Hosted reviewer"}</span></div>
        <code>{agent.model || "Awaiting configuration"}</code>
        {providerStatus[agent.id] && <small>Credential · {providerStatus[agent.id].credential} · {providerStatus[agent.id].status}</small>}
        {agent.role && <p>{agent.role}</p>}
        {agent.fallback_model && <small>Fallback · {agent.fallback_model}</small>}
      </li>)}</ol>
      <h3>Provider switch history</h3>
      {switches.length ? <ol className="provider-history">{switches.map((event, index) => <li key={`${event.at}-${index}`}>
        <strong>{agentLabel(event.agent)}</strong> · {event.previous ? `${event.previous.model} (${event.previous.credential})` : "None"} → {event.current?.model || "Unavailable"}
        <small>{new Date(event.at * 1000).toLocaleString()} · {event.reason}
          {event.current && ` · ${event.current.credential}`}</small>
      </li>)}</ol> : <p className="roster-intro">No switches recorded during this monitor session.</p>}
    </details></div>;
}

const walkthroughSteps = [
  { icon: "↗", label: "Confirm" }, { icon: "◎", label: "Screen" },
  { icon: "⚑", label: "Review" }, { icon: "✓", label: "Resolve" },
];

const walkthroughs = [{
  name: "Routine canteen payment", detail: "Familiar recipient", recipient: "Campus Canteen", amount: 45000, outcome: "Credited",
  steps: [
    ["The sender authorizes the transfer", "The sender checks the name, UPI ID and amount, then slides to pay."],
    ["Laya clears the payment", "Laya compares the amount with the sender’s history with this recipient and checks recent activity. A small canteen payment can clear as routine."],
    ["Specialist review is skipped", "Cleared transfers go straight to settlement. The bank still keeps the screening evidence and any shadow recommendation."],
    ["The receiver gets the credit", "The ledger moves the reserved amount to the canteen. The receiver can verify the credit by looking up the payment reference."],
  ],
}, {
  name: "Unusual amount", detail: "Large jump in spending", recipient: "Campus Canteen", amount: 4500000, outcome: "Returned",
  steps: [
    ["The amount is reserved", "The sender confirms ₹45,000 to the canteen. The sender’s available balance falls while the bank checks the payment."],
    ["Laya flags the outlier", "A payment of ₹45,000 is far above the ₹485 usual amount in this example. The bank records the mismatch and starts a review."],
    ["Six reviewers examine the hold", "Three specialists separately check behaviour, the recipient account and the device. Two advocates argue the ordinary and fraud cases, then the coordinator decides. The panel can clear a rule warning up to ₹20,000, but a sender’s scam report always returns the payment."],
    ["The reservation goes back to the sender", "The anomaly stays unexplained in this example. The sender gets the reservation back and the canteen has no credit."],
  ],
}, {
  name: "Reported scam concern", detail: "Sender reports pressure", recipient: "New recipient", amount: 45000, outcome: "Stopped", report: true,
  steps: [
    ["Someone asks for ₹450 to unlock a refund", "The sender opens Report without paying. No amount or payment authorization is needed."],
    ["The sender selects the recipient", "The sender checks the recipient ID and selects the request to pay to receive money."],
    ["The sender reports the request", "The simulator stops pending payments to this recipient and blocks new payments to them for ten minutes. No model needs to review the report."],
    ["No new payment was sent", "The ₹450 stayed in the sender’s balance. A report cannot undo a payment that already posted."],
  ],
}];

const researchSources = [
  {
    type: "Peer-reviewed study · USENIX Security 2025", title: "Security and Privacy Advice for UPI Users in India",
    finding: "Mungara, Sri Ramulu and Acar interviewed 26 UPI users and reviewed 16 sources of safety advice. They found gaps between what users understood and the guidance available to them.",
    response: "The sender checks the beneficiary and amount before confirming and can report suspicious requests in plain language.",
    links: [["Read the paper", "https://www.usenix.org/conference/usenixsecurity25/presentation/mungara"]],
  }, {
    type: "Consultation · RBI, April 2026", title: "Exploring safeguards in digital payments to curb frauds",
    finding: "The RBI paper discusses payments customers authorize under deception. It considers delayed credit for selected payments, extra safeguards and controls customers can set themselves.",
    response: "The simulator reserves funds for review, gives the sender a cancellation window and includes spending limits and a Stop Switch.",
    links: [["Read the RBI discussion paper", "https://rbi.org.in/Scripts/PublicationsView.aspx?id=23810"]],
  }, {
    type: "Payment network guidance · NPCI", title: "Beneficiary verification and settlement",
    finding: "NPCI’s circular for covered payment flows requires the pre-payment interface to display the ultimate beneficiary name. NPCI also describes clearing and settlement between participating banks.",
    response: "The sender reviews the recipient’s name and UPI ID. The receiver verifies the recorded credit using the payment reference.",
    links: [["Beneficiary verification circular", "https://www.npci.org.in/uploads/UPI_OC_No_101_A_FY_2025_26_Strengthening_beneficiary_name_verification_and_display_during_UPI_transactions_eb7bd7ed72.pdf"],
      ["UPI settlement process", "https://www.npci.org.in/uploads/UPI_Settlement_Process_256f73e1df.pdf"]],
  }, {
    type: "Standards and research · RBI", title: "Failed payments, reversals and fraud",
    finding: "RBI’s payment reports describe adoption and fraud evidence. Its failed-transaction framework distinguishes missing beneficiary credit from missing merchant confirmation.",
    response: "The demo shows pending, credited and returned funds as separate states. It returns a simulated reservation before credit posts.",
    links: [["Report on Currency and Finance", "https://www.rbi.org.in/scripts/PublicationsView.aspx?id=22459"],
      ["Failed-transaction framework", "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11693"]],
  }, {
    type: "Published app guidance", title: "How Google Pay, PhonePe and Paytm address fraud",
    finding: "Google Pay describes temporary blocks for suspicious device activity. PhonePe says it scores transactions and blocks high-risk payments. Paytm explains how users can recognize suspect requests and protect credentials.",
    response: "The demo explains its own holds and lets users verify the receiving ledger. The providers’ scoring models and thresholds are private.",
    links: [["Google Pay", "https://support.google.com/pay/india/answer/17165523?hl=en-IN"],
      ["PhonePe", "https://www.phonepe.com/trust-and-safety/"], ["Paytm", "https://paytm.com/support/money-transfers/paytm-safe-secure-money-transfer-tips"]],
  }, {
    type: "Community reports · Reddit", title: "Scams people reported encountering",
    finding: "Reports described deceptive requests to receive money, fake payment proof and requests to redirect refunds. These accounts supply scenario ideas and carry self-reporting and selection bias.",
    response: "The benchmark uses synthetic scenarios, and the sender can report coercion. The receiver can distinguish a real posted credit from a screenshot or claim.",
    links: [["Marketplace payment report", "https://www.reddit.com/r/IsThisAScamIndia/comments/1vfx39r/help_i_lost_9300_in_an_olx_upi_qr_code_scam/"],
      ["Fake receipt report", "https://www.reddit.com/r/Chennai/comments/1qo3e23/psa_got_scammed_using_a_fake_upi_app_please_be/"],
      ["Redirected refund report", "https://www.reddit.com/r/LegalAdviceIndia/comments/1teunm2/random_person_sent_me_600_on_upi_and_now_multiple/"]],
  },
];

function GuideResearch() {
  return <section className="guide-section" aria-labelledby="guide-research">
    <div className="guide-section-heading"><h2 id="guide-research">Research and sources</h2>
      <p>Open a source to see what it says and how it informed the simulator.</p></div>
    <div className="guide-agents guide-research-list">{researchSources.map((source) => <Card key={source.title} className="guide-agent">
      <details><summary><span><small>{source.type}</small><strong>{source.title}</strong></span>
        <span className="guide-expand" aria-hidden="true">+</span></summary>
        <div className="guide-disclosure guide-research-detail"><p>{source.finding}</p><p><strong>In the simulator</strong><br />{source.response}</p>
          <div className="guide-source-links">{source.links.map(([label, href]) => <a key={href} href={href} target="_blank" rel="noopener noreferrer">{label} ↗</a>)}</div>
        </div>
      </details>
    </Card>)}</div>
  </section>;
}

function GuideBenchmark() {
  const metrics = holdout.screening;
  const weak = holdout.falseHoldCluster;
  const { risky, riskyReturned, legitimate: reviewedLegitimate, legitimateReturned } = holdout.reviewSample;
  const legitimate = metrics.n - metrics.risk;
  const rate = (count, total) => `${(100 * count / total).toFixed(1)}%`;
  return <section className="guide-section" aria-labelledby="guide-benchmark">
    <div className="guide-section-heading"><h2 id="guide-benchmark">Earlier simulation results</h2>
      <p>This run predates immediate safety stops and early returns during review. It does not measure the current policy.</p>
      <p>{metrics.n} synthetic transactions across nine scenario types. Risk examples ranged from {displayMoney(holdout.riskyAmount.minimum)} to {displayMoney(holdout.riskyAmount.maximum)}.</p></div>
    <dl className="guide-results" aria-label="Screening outcomes">
      <div><dt>Risky payments held</dt><dd>{rate(metrics.held_risk, metrics.risk)}</dd><small>{metrics.held_risk} of {metrics.risk} labelled risky</small></div>
      <div><dt>Legitimate payments held</dt><dd>{rate(metrics.held_legit, legitimate)}</dd><small>{metrics.held_legit} of {legitimate} legitimate</small></div>
      <div><dt>Risky payments credited</dt><dd>{metrics.credited_risk}</dd><small>Credits posted on cases that cleared screening</small></div>
      <div><dt>Screening latency</dt><dd>{metrics.screen_latency.p95.toFixed(2)} s</dd><small>95% finished by this time in the isolated runner</small></div>
    </dl>
    <Card className="guide-results-detail"><p className="guide-result-finding"><strong>Most false holds came from {weak.name.toLowerCase()}.</strong>
      {` ${weak.count} of ${weak.total} legitimate payments in this group were held. In ${weak.lowConfidence} of those cases, Laya chose to clear with confidence below the policy minimum.`}</p>
    <details>
      <summary>See the scenario breakdown</summary>
      <table><thead><tr><th scope="col">Scenario</th><th scope="col">Difficulty</th><th scope="col">Holds</th></tr></thead>
        <tbody>{holdout.cohorts.map((cohort) => <tr key={cohort.name}><th scope="row">{cohort.name}</th>
          <td>{cohort.difficulty}</td><td>{cohort.held} of {cohort.count}</td></tr>)}</tbody></table>
      <p>The fixed 70% shadow rule would hold {holdout.shadow.held_risk} risky and {holdout.shadow.held_legit} legitimate payments. It differed from the active decision on {holdout.shadow.different} of {holdout.shadow.scored} scores.</p>
    </details>
    <p>All {metrics.n} ledgers reconciled. In {holdout.replays} separate hosted-review replays of observed holds, {riskyReturned} of {risky} risky payments and {legitimateReturned} of {reviewedLegitimate} legitimate payments were returned. The benchmark stopped the remaining holds after measuring screening.</p>
    <p>Synthetic scenario scores measure the simulator on this workload. Fraud hidden from the supplied payment evidence and performance on real bank traffic require separate validation.</p>
    <details className="guide-earlier-eval"><summary>Earlier 126-payment HTTPS pilot</summary>
      <p>The prior pilot exercised concurrent payments, retry handling, receiver-only receipt access and reconciliation. Its outage drill checked that a lost model connection returned the reserved funds.</p>
    </details>
    </Card>
  </section>;
}

function GuideWalkthrough() {
  const [scenario, setScenario] = useState(0);
  const [step, setStep] = useState(0);
  const sample = walkthroughs[scenario];
  const [title, description] = sample.steps[step];
  const settled = sample.outcome === "Credited";
  const resolved = step === walkthroughSteps.length - 1;
  const steps = sample.report ? ["Request", "Recipient", "Report", "Outcome"].map((label, i) => ({ ...walkthroughSteps[i], label })) : walkthroughSteps;
  const status = resolved ? sample.outcome : sample.report ? "No debit" : settled && step === 2 ? "Cleared to post" : "Reserved";
  const location = resolved || sample.report ? (settled ? `${sample.recipient} balance` : "Sender’s available balance") : "Sender’s reserved balance";

  return <section className="guide-walkthrough" aria-labelledby="walkthrough-title">
    <div className="guide-section-heading"><h2 id="walkthrough-title">Payment walkthrough</h2><p>Choose a scenario. The walkthrough uses example transfers and leaves your balance untouched.</p></div>
    <div className="guide-scenarios" role="group" aria-label="Choose a payment scenario">{walkthroughs.map((option, index) =>
      <Card key={option.name} className="guide-scenario">
        <button type="button" aria-pressed={scenario === index} onClick={() => { setScenario(index); setStep(0); }}>
          <span><strong>{option.name}</strong><small>{option.detail}</small></span>
          <span className="guide-scenario-amount">{displayMoney(option.amount)}</span>
        </button>
      </Card>)}</div>
    <Card className="guide-run">
      <ol className="guide-steps" aria-label="Payment stages">{steps.map(({ icon, label }, index) => <li key={label}>
        <button type="button" aria-current={step === index ? "step" : undefined} onClick={() => setStep(index)}>
          <span aria-hidden="true">{icon}</span>{label}</button></li>)}</ol>
      <div className="guide-stage" aria-live="polite">
        <div className="guide-stage-copy"><h3>{title}</h3><p>{description}</p></div>
        <div className="guide-funds" data-outcome={resolved && settled ? "credited" : resolved ? "returned" : "pending"}>
          <span>{status}</span><strong>{displayMoney(sample.amount)}</strong><small>{location}</small>
        </div>
      </div>
      <div className="guide-step-actions">
        <button type="button" className="quiet" disabled={step === 0} onClick={() => setStep(step - 1)}>Previous</button>
        <button type="button" className="primary" onClick={() => setStep(resolved ? 0 : step + 1)}>
          {resolved ? "Restart walkthrough" : `Next · ${steps[step + 1].label}`}</button>
      </div>
    </Card>
  </section>;
}

function Guide() {
  const { data, error } = useFeed("/api/guide");
  return <div className="guide-workspace"><Intro title="How it works" action={<div className="guide-jumps">
    <a className="quiet link-button guide-jump" href="#guide-research">Research and sources ↓</a>
    <a className="quiet link-button guide-jump" href="#guide-benchmark">Benchmark results ↓</a></div>}>
    Follow a simulated UPI payment from confirmation to credit or reversal.</Intro><Notice error>{error}</Notice>
    <GuideWalkthrough />
    <section className="guide-section" aria-labelledby="guide-agents"><div className="guide-section-heading">
      <h2 id="guide-agents">Who makes each decision?</h2><p>After safety and spending checks, Laya screens payments of ₹250 or more, confirmed retries and smaller payments with unusual activity. An unfamiliar device, a new recipient account or a scam report also sends a payment to review. Releasing a hold requires all six assessments, the coordinator’s support and fewer than two specialist objections. The panel may clear a rule warning up to ₹20,000. If those conditions become impossible, the ledger returns the funds early.</p></div>
      <div className="guide-agents">{data?.agents.map((agent) => <Card key={agent.id} className="guide-agent">
        <details><summary><span><strong>{agent.name}</strong><small>{agent.id === "laya" ? "Screening and final advice" : "Advises on held payments"}</small></span>
          <span className="guide-expand" aria-hidden="true">+</span></summary>
          <div className="guide-disclosure"><p>{agent.role}</p><code>{agent.model || "Awaiting provider configuration"}</code>
            {agent.fallback_model && <small className="fallback-label">Fallback · {agent.fallback_model}</small>}
            {agent.source && <a className="fallback-label" href={agent.source} target="_blank" rel="noopener noreferrer">View Laya source ↗</a>}</div>
        </details></Card>)}</div>
    </section>
    <GuideResearch />
    <GuideBenchmark />
    <section className="guide-section" aria-labelledby="guide-protections"><div className="guide-section-heading"><h2 id="guide-protections">Payment protections</h2></div>
      <div className="guide-protections">
        <Card><details><summary>Before you pay</summary><p>Check the recipient name and UPI ID. Report pressure in the Sender form. Use spending limits or the Stop Switch to control new transfers.</p>
          <a href="https://www.npci.org.in/fraud-awareness" target="_blank" rel="noopener noreferrer">NPCI fraud awareness ↗</a></details></Card>
        <Card><details><summary>While funds are reserved</summary><p>The sender can cancel a pending transfer. If a review approves release, the sender gets 20 seconds from that decision to cancel. An incomplete review or expired deadline returns the reservation.</p></details></Card>
        <Card><details><summary>Check what reached the receiver</summary><p>Use the reference shown in Sender to check Receiver’s ledger. Confirm credit before paying again or issuing a refund.</p>
          <a href="https://www.npci.org.in/product/myupi.html" target="_blank" rel="noopener noreferrer">NPCI MyUPI help ↗</a></details></Card>
        <Card><details><summary>Understand shadow scoring</summary><p>The bank compares active screening with a fixed 70% confidence rule on the same model output. The comparison is read-only. The confidence is for the model’s choice and has no fraud calibration.</p></details></Card>
        <Card><details><summary>Report suspected fraud</summary><p>Contact your bank using its official channels. In India, you can report financial cyber fraud through 1930 or the National Cyber Crime Reporting Portal. Keep your payment reference.</p>
          <a href="https://cybercrime.gov.in/" target="_blank" rel="noopener noreferrer">National Cyber Crime Reporting Portal ↗</a></details></Card>
      </div>
    </section>
  </div>;
}

function App() {
  const { data, error } = useFeed("/api/session");
  const user = data?.user;
  const accounts = data?.accounts || [];
  const dialog = useRef(null);
  const [filter, setFilter] = useState("");
  const [choice, setChoice] = useState(parameters.get("account") || (parameters.get("next") === "/sender" ? "sender" : "bank"));
  const showPicker = (group = "") => {
    setFilter(group);
    if (!dialog.current?.open && accounts.length) dialog.current?.showModal();
  };
  useEffect(() => {
    function shortcut(event) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" && accounts.length) {
        event.preventDefault();
        showPicker();
      }
    }
    document.addEventListener("keydown", shortcut);
    return () => document.removeEventListener("keydown", shortcut);
  }, [accounts.length]);
  useEffect(() => {
    if (role === "login" && user && !parameters.has("switch") && !parameters.has("account")) location.replace("/" + user.role);
  }, [user]);
  return <div className="react-shell"><a className="skip-link" href="#main-content">Skip to content</a>
    <aside className="workspace-menu"><a className="brand" href="/"><span className="mark" aria-hidden="true"><span /><span /><span /></span>
      <span>UPI Fraud Monitor</span></a><nav className="workspace-nav" aria-label="Interfaces">{Object.entries(views).map(([id, name]) =>
        <a key={id} href={"/" + id} aria-current={role === id ? "page" : undefined} onClick={(event) => {
          if (id === "guide" || user?.role === id || !accounts.length || event.ctrlKey || event.metaKey || event.shiftKey) return;
          event.preventDefault(); showPicker(id);
        }}><span className="nav-icon" aria-hidden="true">{icons[id]}</span><span>{name}</span></a>)}</nav></aside>
    <div className="workspace-content"><div className="workspace-toolbar">
      <GlassSurface className="toolbar-glass" width="100%" height="auto" borderRadius={20} refraction={false} backgroundOpacity={0.68} saturation={1.12}>
        <header className="workspace-bar"><strong>{views[role] || "Account access"}</strong>
      <div className="workspace-actions"><span className="environment"><span className="indicator" aria-hidden="true" />Simulated funds</span><button className="account-trigger" aria-haspopup="dialog" onClick={() => showPicker()}>
        <span className="account-avatar" aria-hidden="true">⇄</span><span><strong>{user?.name || "Choose account"}</strong><small>{user ? "Switch account" : "Sign in"}</small></span>
      </button></div></header></GlassSurface></div>
      <main id="main-content"><Notice error>{error}</Notice>{role === "guide" ? <Guide /> :
        role === "login" ? <Login accounts={accounts} choice={choice} allowRemember={data?.allow_remember ?? false} /> :
          user?.role === role ? ({ sender: <Sender />, receiver: <Receiver user={user} />, bank: <Bank /> })[role] : null}</main>
    </div><Switcher dialog={dialog} user={user} accounts={accounts} filter={filter} setChoice={setChoice} /></div>;
}

createRoot(document.getElementById("root")).render(<App />);
