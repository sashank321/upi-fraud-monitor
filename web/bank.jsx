import { useEffect, useRef, useState } from "react";
import { role, parameters, displayMoney, timestamp, activityTime, paymentStatus, isPendingPayment, isPreviousDecision, api, useFeed, Card, Intro, Notice, Badge, Transfers } from "./common.jsx";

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
      ["Agent review", !live && !reviews.size ? "Skipped" : reviewers.length ? `${reviews.size} of ${reviewers.length} assessments` : "Only when there is a concern",
        !live && !reviews.size ? "skipped" : panelComplete || final ? "done" : payment?.status === "held" && !waitingForDecision ? "active" : ""],
      [payment?.cancelled_by ? "Sender cancelled" : "Final decision", payment?.cancelled_by ? "Sender stopped the payment" :
        returned ? "Policy returned the funds" : cleared ? "Payment cleared" : final && isPreviousDecision(final) ? "Hosted agent weighs the evidence" : "Rules and the panel decide",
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

function SenderCheck({ check }) {
  if (!check || !(check.own_choice || check.device_confirmed)) return null;
  return <div className="decision-summary"><strong>What the sender confirmed</strong>
    {check.own_choice && <p>They saw why this payment is unusual and said nobody was telling them to pay.</p>}
    {check.device_confirmed && <p>They entered their password on the new phone. It is limited to ₹5,000 in 24 hours.</p>}
    <small>A pressured person may still answer this way.</small></div>;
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
    {detail.bank_note && <div className="decision-summary bank-note"><strong>In short</strong>{detail.bank_note.split(/(?=Looks normal:)/).map((line) => <p key={line}>{line.trim()}</p>)}</div>}
    <ScreeningRisk risk={screen?.assessment?.risk} />
    <ContextEvidence context={detail.context} />
    <SenderCheck check={detail.sender_check} />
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
      {reviewTurns.length > 0 && <small>{agree} of {reviewTurns.length} recorded assessments support release. Release needs all six assessments, the coordinator’s support and fewer than two specialist objections. Laya’s choice is advice only.</small>}
    </div>}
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
      ({ system: "Ledger protection", "waiting-period": "Waiting period", sender: turn.decision === "reverse" ? "Sender cancellation" : "Sender confirmation" })[turn.agent] || "Recorded agent";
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

export function Bank() {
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
        <Transfers items={shown} current={payment?.id} choose={choose} empty="No transfers match this view." /></Card></div>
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
