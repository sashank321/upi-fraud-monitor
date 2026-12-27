import { useEffect, useState } from "react";
import SpotlightCard from "./react-bits/SpotlightCard.jsx";

export const views = { sender: "Sender", receiver: "Receiver", bank: "Bank operations", guide: "How it works" };
export const icons = { sender: "↗", receiver: "↙", bank: "◎", guide: "≡" };
export const role = location.pathname.slice(1) || "login";
export const parameters = new URLSearchParams(location.search);
export const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
export const displayMoney = (amount) => amount === undefined ? "—" : money.format(amount / 100);
export const timestamp = (seconds) => new Date(seconds * 1000).toLocaleTimeString("en-IN");

export const activityTime = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric",
  hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });

export const statuses = { screening: "Screening", held: "Held for agent review", settled: "Settled",
  cancelled: "Reversed", cancelled_by_sender: "Cancelled by sender", expired: "Expired and refunded" };

export const paymentStatus = (payment) => payment?.cancelled_by ? "cancelled_by_sender" : payment?.status;


export const isPendingPayment = (payment) => ["screening", "held"].includes(payment?.status);

export const timeLeft = (deadline) => {
  const seconds = Math.max(0, Math.ceil(deadline - Date.now() / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};

export const layaModel = "convaiinnovations/laya";
export const isPreviousDecision = (turn) => turn.agent === "laya" && turn.model !== layaModel;

export async function api(path, body, { signal, headers } = {}) {
  let response;
  try {
    response = await fetch(path, { signal, ...(body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body),
    }) });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw Object.assign(new Error("No internet connection. Check your network and try again."), { offline: true });
  }
  const data = response.headers.get("Content-Type")?.startsWith("application/json") ? await response.json() : null;
  if (!response.ok) throw Object.assign(new Error(data?.error || "The workspace is busy or unavailable. Try again shortly."),
    { status: response.status, details: data });
  if (!data) throw new Error("Could not read the workspace response.");
  return data;
}

export function useFeed(path, interval = 0, retain = false) {
  const [value, setValue] = useState({ data: null, error: "", path });
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let timer;
    async function poll() {
      let failed = false;
      try {
        const data = await api(path, undefined, { signal: controller.signal });
        if (!controller.signal.aborted) setValue({ data, error: "", offline: false, path });
      } catch (error) {
        if (controller.signal.aborted) return;
        if ([401, 403].includes(error.status)) location.replace("/");
        else setValue((current) => ({ data: current.path === path ? current.data : null, error: error.message, offline: Boolean(error.offline), path }));
        failed = true;
      }
      // A page that loads its data once must still recover from one lost request.
      const wait = interval || (failed ? 3000 : 0);
      if (wait && !controller.signal.aborted) timer = setTimeout(poll, document.hidden ? Math.max(5000, wait) : wait);
    }
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [path, interval]);
  return value.path === path || retain ? value : { data: null, error: "" };
}

export function Card({ children, dark = false, className = "", ...props }) {
  return <SpotlightCard theme={dark ? "dark" : "light"} spotlightColor={dark ? "#8979f2" : "#a294ff"}
    intensity={.3} proximity={28} className={`panel bit-panel ${dark ? "bit-dark" : ""} ${className}`} {...props}>
    {children}
  </SpotlightCard>;
}

export function Intro({ title, children, action }) {
  return <section className="page-heading"><div><h1>{title}</h1>
    <p>{children}</p></div>{action}</section>;
}

export function Notice({ children, error = false }) {
  return children ? <p className={`inline-notice ${error ? "notice-error" : ""}`} role="status">{children}</p> : null;
}

export function Badge({ status }) {
  return <span className={`badge ${status}`}>{statuses[status] || status}</span>;
}

export function Transfers({ items, current, choose, incoming = false, references = false, empty = "No payments yet." }) {
  if (!items.length) return <p className="empty-state">{empty}</p>;
  return <div className="transfer-list">{items.map((item) => {
    const content = <><span className="transfer-identity"><span className="transfer-avatar" aria-hidden="true">{incoming ? "↙" : "↗"}</span>
      <span><strong>{incoming ? "Incoming transfer" : item.recipient}</strong><small>{activityTime.format(item.created_at * 1000)}
      {item.retry_of ? " · Confirmed retry" : item.retry_id ? " · Retried" : ""}</small></span>
      </span><span className="transfer-side"><strong>{displayMoney(item.amount)}</strong>
        {incoming ? <span className={`badge ${item.status}`}>{item.status === "settled" ? "Credited" : isPendingPayment(item) ? "Awaiting credit" : "No credit"}</span>
          : <Badge status={paymentStatus(item)} />}</span></>;
    return choose ? <button className={`transfer-row ${current === item.id ? "selected" : ""}`} aria-pressed={current === item.id}
      key={item.id} onClick={() => choose(item.id)}>{content}</button> :
      <div className="transfer-row" key={item.id}>{content}
        {references && <details className="receipt-reference"><summary>Payment reference</summary>
          <input aria-label="Payment reference" value={item.id} readOnly onFocus={(event) => event.target.select()} /></details>}
      </div>;
  })}</div>;
}

export function amountInPaise(value) {
  const text = value.trim().replace(/^₹\s*/, "");
  if (!/^(?:\d{1,6}|\d{1,3},\d{3}|\d{1,2},\d{2},\d{3})(?:\.\d{1,2})?$/.test(text)) return null;
  const [whole, fraction = ""] = text.replaceAll(",", "").split(".");
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
}

export function Wallet({ title, amount, reserved, reservedLabel }) {
  return <Card dark className="wallet-card"><div className="wallet-heading"><h2>{title}</h2><span aria-hidden="true">₹</span></div>
    <strong className="wallet-amount">{displayMoney(amount)}</strong>
    {reserved !== undefined && <div className="wallet-reserved"><span>{reservedLabel}</span><strong>{displayMoney(reserved)}</strong></div>}
    <span className="wallet-rings" aria-hidden="true" />
  </Card>;
}
