import { useEffect, useRef, useState } from "react";
import SlideCommit from "./react-bits/SlideCommit.jsx";
import Stepper, { Step } from "./react-bits/Stepper.jsx";
import { role, displayMoney, isPendingPayment, timeLeft, api, useFeed, Card, Intro, Notice, amountInPaise, Wallet } from "./common.jsx";
import { Outcome, PayerQuestion, PaymentHistory, RecipientWarning, SavedPayments, ScamHelp, keepPayments, savedPayments } from "./payer.jsx";
import { Icon } from "./icons.jsx";
import { payerWords } from "./payer-words.mjs";
import { QrCheck } from "./qr.jsx";
import { PractiseButton, ShowShop } from "./shop-tools.jsx";
import { LanguagePicker, fill, useLanguage } from "./speech.jsx";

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
      Daily total {controls.limits.daily == null ? "unlimited" : displayMoney(controls.limits.daily)} ·{" "}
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
  woken_account: "Recipient account unused for 5 months until now",
  reported_account: "Recipient reported by 3 people",
};

export function Sender() {
  const { data, error, offline } = useFeed("/api/sender", 900);
  const [language, setLanguage] = useLanguage();
  const words = payerWords[language];
  const [ask, setAsk] = useState(null);
  const [helpFor, setHelpFor] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [saved, setSaved] = useState(() => savedPayments("sender"));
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
  const authorizePayment = () => submit();
  async function submit(answers) {
    if (inFlight.current || (!ask && !pending && (!review || controls?.paused || !confirmTo || stops[review.payee]))) return;
    inFlight.current = true;
    const draft = ask?.draft || pending || { ...review, key: requestKey() };
    const paise = amountInPaise(draft.amount);
    updatePending(draft);
    setReportResult(null);
    setBusy(true);
    setError("");
    try {
      const { id } = await api("/api/transfers", {
        payee: draft.payee, amount: paise, safety_signals: draft.safetySignals,
        scenario: draft.scenario || "usual", ...(draft.scan ? { scan: draft.scan } : {}), ...(answers ? { answers } : {}),
      },
        { headers: { "Idempotency-Key": draft.key } });
      updatePending(null);
      setAsk(null);
      setReview(null);
      setAmount("");
      setScenario("usual");
      setScan(null);
      setSubmitted({ id, amount: paise, recipient: data?.recipients.find((item) => item.id === draft.payee)?.name || draft.payee });
      setReceipt(id);
    } catch (error) {
      if (error.status === 428) {
        // Nothing was reserved. Ask, then send the same request with the answers.
        updatePending(null);
        setReview(draft);
        setAsk({ draft, paise, needs: error.details.needs, facts: error.details.facts });
        return;
      }
      if (error.status) updatePending(null);
      if (ask && error.status === 401) throw error;
      setAsk(null);
      setReview(null);
      setError(error.offline ? words.offline : error.message);
      throw error;
    }
    finally { inFlight.current = false; setBusy(false); }
  }
  function leaveQuestion() {
    setAsk(null);
    setAttempt((value) => value + 1);
  }
  const warningFor = (id) => ({ reported_account: "reported", new_account: "new" })[scenario] || data?.recipients.find((item) => item.id === id)?.warning;
  function saveForLater() {
    setSaved(keepPayments("sender", [{ payee: ask.draft.payee, amount: ask.draft.amount, at: Date.now() }, ...saved]));
    setAsk(null); setReview(null); setAmount(""); setScan(null);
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
  return <div className="sender-workspace" lang={language}><Intro title={words.title} action={<LanguagePicker value={language} onChange={setLanguage} />}>{words.intro}</Intro><Notice error>{offline ? words.offline : error}</Notice>
    {ask && <PayerQuestion ask={ask} language={language} name={data?.recipients.find((item) => item.id === ask.draft.payee)?.name || ask.draft.payee} onAnswer={submit} onSave={saveForLater} onClose={leaveQuestion}
      onReport={() => { setReportTarget(ask.draft.payee); setAsk(null); setReview(null); }} />}
    {helpFor && <ScamHelp payment={helpFor} language={language} simulated address={data?.recipients.find((item) => item.id === helpFor.payee)?.address || helpFor.payee}
      onClose={() => setHelpFor(null)} onReport={(payee) => { setHelpFor(null); setReportTarget(payee); }} />}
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
        <PaymentReceipt key={receipt} words={words} language={language} onHelp={setHelpFor} payment={payment || (submitted?.id === receipt ? submitted : null)} observed={Boolean(payment)} reference={receipt} heading={receiptHeading}
          onReport={setReportTarget} onCancel={data?.can_cancel ? setCancelTarget : undefined} onNew={() => { setReceipt(""); setError(""); setReportResult(null); }} /> :
        <><div className="panel-title"><h2>{words.form}</h2><span className="section-icon" aria-hidden="true"><Icon name="send" /></span></div>
        <form onSubmit={reviewPayment}>
        <Stepper theme="light" frame={false} step={confirming ? 2 : 1} disableStepIndicators showFooter={false} width="100%" transition="none">
        <Step title={words.step1}><div className="transfer-form">
        {data?.shops?.length > 0 && <button type="button" className="quiet full-width scan-button" onClick={() => setScanning(true)}><Icon name="scan" /> {words.scan}</button>}
        {scan && scan.payee === payee && <Notice>{fill(words.checked, { name: recipient?.name })}</Notice>}
        <fieldset className="recipient-options"><legend>{words.to}</legend>
          {data?.recipients.map((account) => <label key={account.id} className="recipient-option">
            <input type="radio" name="payee" value={account.id} checked={payee === account.id}
              onChange={() => { setPayee(account.id); setScan(null); }} required />
            <span className="recipient-avatar" aria-hidden="true">{account.name[0]}</span>
            <span><strong>{account.name}</strong><small>{account.address}</small>{payee === account.id && <RecipientWarning warning={warningFor(account.id)} words={words} />}</span>
            <span className="recipient-radio" aria-hidden="true" />
          </label>)}
        </fieldset>
        <label htmlFor="amount">{words.amount}</label><div className="amount-field"><span aria-hidden="true">₹</span>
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
          {words.worried}
        </button>}
        {stops[payee] && <Notice error>Payments to {recipient?.name} are paused after a safety report. Time left {timeLeft(stops[payee])}.</Notice>}
        {controls?.paused && <Notice error>{words.paused}</Notice>}
        <button className="primary full-width" disabled={!data || controls?.paused || !!stops[payee]}>{words.next}</button>
        </div></Step>
        <Step title={words.step2}>{confirming && <div className="payment-confirm">
          <div className="confirm-beneficiary"><span className="recipient-avatar" aria-hidden="true">{confirmTo?.name[0] || "₹"}</span><span>To <strong>{confirmTo?.name || confirming.payee}</strong>
            <small>{confirmTo?.address}</small><RecipientWarning warning={warningFor(confirming.payee)} words={words} /></span></div>
          <strong className="confirm-amount" ref={confirmationHeading} tabIndex={-1}>{displayMoney(amountInPaise(confirming.amount))}</strong>
          <p className="payment-from">{words.from}</p>
          {stops[confirming.payee] && <Notice error>A safety report has paused payments to this recipient.</Notice>}
          {pending && !review ? <div className="recover-payment">
            <Notice>The original request will be checked before any new debit.</Notice>
            <button type="button" className="primary" disabled={busy} onClick={() => authorizePayment().catch(() => {})}>Recover submission</button>
          </div> : <><PaymentSlider onConfirm={authorizePayment} disabled={busy || controls?.paused || !confirmTo || !!stops[confirming.payee]}
            label={words.slide} key={attempt} />
          <button type="button" className="quiet edit-payment" disabled={busy} onClick={() => { setReview(null); setError(""); }}>{words.edit}</button></>}
        </div>}</Step>
        </Stepper>
      </form><Notice error>{errorText}</Notice></>}</Card>
      <div className="payment-side"><Wallet title={words.balance} amount={data?.account.available} reserved={data?.account.reserved} reservedLabel={words.reserved} />
      {controls && <PaymentControls controls={controls} recipients={data.recipients} onChange={setControlUpdate} />}
      <Card><PractiseButton language={language} /></Card></div>
    </div>
    <Card className="timeline"><h2>{words.history}</h2>
      <SavedPayments items={saved} words={words} names={Object.fromEntries((data?.recipients || []).map((item) => [item.id, item.name]))}
        onForget={(item) => setSaved(keepPayments("sender", saved.filter((other) => other !== item)))}
        onOpen={(item) => { setSaved(keepPayments("sender", saved.filter((other) => other !== item))); setReceipt(""); setReview(null); setScan(null); setError(""); setPayee(item.payee); setAmount(item.amount); scrollTo({ top: 0, behavior: "smooth" }); }} />
      <PaymentHistory payments={data?.transfers || []} words={words} stops={stops} onReport={setReportTarget} onHelp={setHelpFor}
        onCancel={data?.can_cancel ? setCancelTarget : undefined}
        onRetry={data?.retries_enabled && !controls?.paused ? setRetryTarget : undefined} retriedId={retryReceipt?.retry_of} /></Card>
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
    {width > 0 && <SlideCommit width={width} height={56} radius={12} returnBounce={.14} landingDip={0}
      trackColor="#2f55d4" handleColor="#ffffff" successColor="#bfe5cf" dangerColor="#ffc9c2" icon={<Icon name="next" size="24" />}
      label={label} doneLabel="Submitted" errorLabel="Check payment status" disabled={disabled} onConfirm={onConfirm} />}
    <span id="pay-slide-instructions" className="visually-hidden">Drag to the end and release. On a keyboard, press End and then Enter, or use the confirm button below.</span>
    <details className="payment-alternative"><summary>Use a button instead</summary>
      <button type="button" className="quiet" disabled={disabled} onClick={() => onConfirm().catch(() => {})}>Confirm payment</button>
    </details>
  </div>;
}

function PaymentReceipt({ payment, observed, reference, heading, words, language, onCancel, onNew, onReport, onHelp }) {
  const input = useRef(null);
  const [copied, setCopied] = useState(false);
  const posted = observed && payment.status === "settled";
  const pending = !observed || isPendingPayment(payment);
  return <div className={`payment-receipt receipt-${posted ? "posted" : pending ? "pending" : "returned"}`}>
    <div className="receipt-state" role="status">
      <span className="receipt-symbol" aria-hidden="true"><Icon name={posted ? "check" : pending ? "waiting" : "returned"} /></span>
      <h2 tabIndex={-1} ref={heading}>{posted ? words.sent : pending ? words.progress : words.back}</h2>
      {payment && <p><strong>{displayMoney(payment.amount)}</strong> {fill(words.toName, { name: payment.recipient })}</p>}
      <p>{posted ? words.reached : pending ? words.notYet : words.safe}</p>
    </div>
    {posted && payment.sign && <ShowShop payment={payment} language={language} />}
    <div className="receipt-copy"><label htmlFor="new-payment-reference">{words.reference}</label>
      <input id="new-payment-reference" type="text" readOnly value={reference} ref={input} onFocus={(event) => event.target.select()} />
      <button type="button" className="quiet" onClick={async () => {
        try { await navigator.clipboard.writeText(reference); setCopied(true); }
        catch { input.current.focus(); input.current.select(); }
      }}>{copied ? words.copied : words.copyShort}</button>
    </div>
    {observed && <Outcome payment={payment} words={words} />}
    {onCancel && observed && isPendingPayment(payment) && <div className="payer-actions"><button type="button" className="quiet" onClick={() => onCancel(payment)}>{words.cancel}</button>
      <button type="button" className="quiet" onClick={() => onReport(payment.payee)}>{words.report}</button></div>}
    {posted && <button type="button" className="quiet" onClick={() => onHelp(payment)}>{words.wrong}</button>}
    <button type="button" className="quiet" onClick={onNew}>{words.another}</button>
  </div>;
}
