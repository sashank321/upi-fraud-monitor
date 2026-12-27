import { useState } from "react";
import { Card, Notice, api, displayMoney, timestamp, useFeed } from "./common.jsx";
import { ShopCode } from "./qr.jsx";
import { shopWords } from "./shop-words.mjs";
import { LanguagePicker, fill, useLanguage } from "./speech.jsx";

/* A separate page for a family member or worker. It never shows a balance and cannot send money. */
export function Helper() {
  const { data, error } = useFeed("/api/helper", 1200);
  const [language, setLanguage] = useLanguage();
  const words = shopWords[language];
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  async function join(event) {
    event.preventDefault();
    setBusy(true); setProblem("");
    try { await api("/api/helper/join", { code, name }); location.reload(); }
    catch (failure) { setProblem(failure.message); setBusy(false); }
  }
  if (!data) return <main className="helper-page"><Notice error={Boolean(error)}>{error || "…"}</Notice></main>;
  if (!data.joined) return <main className="helper-page" lang={language}><Card><LanguagePicker value={language} onChange={setLanguage} /><h1>{words.join}</h1><p>{words.joinHow}</p>
    <form onSubmit={join}><label htmlFor="helper-code">{words.joinCode}</label>
      <input id="helper-code" className="helper-code-input" inputMode="numeric" autoComplete="one-time-code" maxLength={7} required value={code} onChange={(event) => setCode(event.target.value)} />
      <label htmlFor="helper-name">{words.joinName}</label><input id="helper-name" maxLength={30} autoComplete="given-name" required value={name} onChange={(event) => setName(event.target.value)} />
      <button type="submit" className="primary full-width" disabled={busy}>{words.joinGo}</button></form><Notice error>{problem}</Notice></Card></main>;
  return <main className="helper-page" lang={language}><p className="helper-where"><strong>{fill(words.helping, { shop: data.account.name })}</strong><span>{words.helperNote}</span></p>
    <Card><ShopCode api={api} shop={data.shop} account={data.account} demo={data.demo} payments={data.payments} offline={Boolean(error)} rupees={displayMoney} clock={timestamp} helper /></Card>
    <Card><h2>{words.arrived}</h2>{data.payments.length ? <ul className="helper-payments">{data.payments.map((item) => <li key={item.id}><strong>✓ {displayMoney(item.amount)}</strong><span>{timestamp(item.resolved_at)}</span></li>)}</ul> :
      <p className="muted">{words.none}</p>}</Card>
    <button type="button" className="quiet full-width" onClick={async () => { try { await api("/api/helper/leave", {}); location.reload(); } catch (failure) { setProblem(failure.message); } }}>{words.leave}</button><Notice error>{problem}</Notice></main>;
}
