import { useEffect, useRef, useState } from "react";
import { Card, Notice, api, displayMoney, timeLeft, timestamp } from "./common.jsx";
import { Icon } from "./icons.jsx";
import { PracticeDialog } from "./practice.jsx";
import { pictures, shopWords, signName } from "./shop-words.mjs";
import { fill, useLanguage } from "./speech.jsx";

const Picture = ({ sign }) => <span className="shop-sign-picture" aria-hidden="true">{pictures[sign.picture]?.[0] || "▣"}<b>{sign.number}</b></span>;

/* The payer turns the phone around. No balance is shown here, and the clock moves so an old photo stands out. */
export function ShowShop({ payment, language }) {
  const words = shopWords[language];
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer); }, []);
  return <section className="show-shop" lang={language} aria-label={words.show}><strong>{words.show}</strong>
    <span className="visually-hidden">{signName(payment.sign, language)}</span><Picture sign={payment.sign} />
    <span className="show-shop-amount">{displayMoney(payment.amount)}</span><span>{payment.recipient} · {timestamp(payment.resolved_at)}</span>
    <small>{words.now} {new Date(now).toLocaleTimeString("en-IN")}</small><small>{words.showNote}</small></section>;
}

export function ShopSign({ sign, language, onWrong }) {
  const words = shopWords[language];
  return <section className="shop-sign"><span>{words.sign}</span><span className="visually-hidden">{signName(sign, language)}</span><Picture sign={sign} />
    <small>{words.signHow}</small><button type="button" className="quiet" onClick={onWrong}>✕ {words.signWrong}</button></section>;
}

export function HelperPhones({ helpers }) {
  const [language] = useLanguage();
  const words = shopWords[language];
  const [invite, setInvite] = useState(null);
  const [error, setError] = useState("");
  const [, tick] = useState(0);
  const known = useRef(helpers.length);
  useEffect(() => { if (helpers.length > known.current) setInvite(null); known.current = helpers.length; }, [helpers.length]);
  useEffect(() => {
    if (!invite) return undefined;
    const timer = setInterval(() => (Date.now() / 1000 > invite.expires_at ? setInvite(null) : tick((value) => value + 1)), 1000);
    return () => clearInterval(timer);
  }, [invite]);
  const run = async (work) => { setError(""); try { await work(); } catch (problem) { setError(problem.message); } };
  return <Card className="helper-phones"><div lang={language}><h2>{words.helpers}</h2><p>{words.helpersHow}</p>
    {helpers.length ? <ul>{helpers.map((item) => <li key={item.id}><strong>{item.name}</strong><button type="button" className="quiet" onClick={() => {
      if (window.confirm(fill(words.removeSure, item))) run(() => api("/api/receiver/helper-remove", { id: item.id }));
    }}>{words.remove}</button></li>)}</ul> : <p className="muted">{words.noHelpers}</p>}
    {invite ? <div className="helper-code" role="status"><strong>{invite.code.slice(0, 3)} {invite.code.slice(3)}</strong><span>{words.code}</span>
      <small>{fill(words.codeHow, { address: `${location.host}/helper` })} {timeLeft(invite.expires_at)}</small></div> :
      <button type="button" className="quiet full-width" onClick={() => run(async () => setInvite(await api("/api/receiver/helper-invite", {})))}>+ {words.add}</button>}
    <Notice error>{error}</Notice></div></Card>;
}

export function PractiseButton({ language }) {
  const words = shopWords[language];
  const [open, setOpen] = useState(false);
  return <><button type="button" className="quiet full-width practise-button" onClick={() => setOpen(true)}><span className="section-icon" aria-hidden="true"><Icon name="target" /></span><span><strong>{words.practise}</strong><small>{words.practiseShort}</small></span></button>
    {open && <PracticeDialog language={language} onClose={() => setOpen(false)} />}</>;
}
