import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import GradientText from "./react-bits/GradientText.jsx";
import GlassSurface from "./react-bits/GlassSurface.jsx";
import { Bank } from "./bank.jsx";
import { views, icons, role, parameters, displayMoney, timestamp, isPendingPayment, api, useFeed, Card, Intro, Notice, Transfers, Wallet } from "./common.jsx";
import { Guide } from "./guide.jsx";
import { ShopCode } from "./qr.jsx";
import { Sender } from "./sender.jsx";
import { Helper } from "./helper.jsx";
import { HelperPhones } from "./shop-tools.jsx";
import "./app.css";
import "./workspace.css";
import "./design.css";
import "./payments-workspace.css";
import "./guide.css";
import "./theme.css";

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
      <h1><GradientText colors={["#ffffff", "#dcebe2", "#a9d4bd"]} animationSpeed={18}>UPI Fraud Monitor</GradientText></h1>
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
    {account && data.shop && <HelperPhones helpers={data.shop.helpers} />}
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

createRoot(document.getElementById("root")).render(role === "helper" ? <Helper /> : <App />);
