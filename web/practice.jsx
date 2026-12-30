import { useEffect, useRef, useState } from "react";
import { Icon } from "./icons.jsx";
import { practiceWords, round } from "./practice-stories.mjs";
import { fill, speak } from "./speech.jsx";

/* Short stories with an answer straight away. Shared by the simulator and the counter check. */
export function Practice({ language, onClose }) {
  const words = practiceWords[language];
  const heading = useRef(null);
  const [cards, setCards] = useState(round);
  const [at, setAt] = useState(0);
  const [answer, setAnswer] = useState(null);
  const [missed, setMissed] = useState([]);
  const [mute, setMute] = useState(false);
  const card = cards[at];
  const text = card?.story[language];
  const right = answer === "right";
  const said = !card ? `${fill(words.score, { right: cards.length - missed.length, total: cards.length })} ${words.rule}` :
    answer ? `${right ? words.good : words.bad} ${card.story.scam ? words.wasScam : words.wasFine} ${text.why}` : `${text.story} ${words.title}`;
  useEffect(() => { heading.current?.focus(); setMute(!speak(said, language)); return () => window.speechSynthesis?.cancel(); }, [said, language]);
  const listen = <><button type="button" className="quiet plain" onClick={() => setMute(!speak(said, language))}><Icon name="speaker" /> {words.listen}</button>{mute && <p className="muted note">{words.noVoice}</p>}</>;
  function start(items) { setCards(round(items)); setAt(0); setAnswer(null); setMissed([]); }
  function choose(value) { setAnswer(value); if (value === "wrong") setMissed((list) => [...list, card.story]); }
  if (!card) return <section className="practice" lang={language}><span className="practice-icon" aria-hidden="true">{missed.length ? "💪" : "🏆"}</span>
    <h2 ref={heading} tabIndex={-1}>{fill(words.score, { right: cards.length - missed.length, total: cards.length })}</h2><p className="practice-rule">{words.rule}</p>{listen}
    {missed.length > 0 && <button type="button" className="primary" onClick={() => start(missed)}>{words.again}</button>}
    <button type="button" className="quiet plain" onClick={() => start()}>{words.restart}</button><button type="button" className="quiet plain" onClick={onClose}>{words.close}</button></section>;
  const choices = card.flip ? ["wrong", "right"] : ["right", "wrong"];
  return <section className="practice" lang={language}><small>{fill(words.step, { n: at + 1, total: cards.length })}</small>
    <span className={`practice-icon ${answer || ""}`} aria-hidden="true">{answer ? <Icon name={right ? "check" : "close"} /> : card.story.icon}</span>
    {answer ? <><h2 ref={heading} tabIndex={-1}>{right ? words.good : words.bad} {card.story.scam ? words.wasScam : words.wasFine}</h2><p>{text.why}</p>{listen}
      <button type="button" className="primary" onClick={() => { setAt(at + 1); setAnswer(null); }}>{words.next} →</button></> :
      <><p className="practice-story">{text.story}</p><h2 ref={heading} tabIndex={-1}>{words.title}</h2>{listen}
        {/* Both buttons look the same, so colour gives nothing away. */}
        {choices.map((value) => <button type="button" className="quiet practice-choice" key={value} onClick={() => choose(value)}>{text[value]}</button>)}</>}
    {!answer && <button type="button" className="practice-close" onClick={onClose}>{words.close}</button>}</section>;
}

export function PracticeDialog({ language, onClose }) {
  const dialog = useRef(null);
  useEffect(() => { dialog.current.showModal(); }, []);
  return <dialog ref={dialog} className="modal" aria-label={practiceWords[language].title} onClose={onClose}><div className="modal-box payer-question">
    <Practice language={language} onClose={() => dialog.current.close()} /></div></dialog>;
}
