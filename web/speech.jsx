import { useEffect, useState } from "react";

// Hindi and Telugu wording needs a check by native speakers before use outside the simulator.
export const voices = { en: ["English", "en-IN", "Listen"], hi: ["हिन्दी", "hi-IN", "सुनिए"], te: ["తెలుగు", "te-IN", "వినండి"] };
const languageKey = "upi-language";
export const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key] ?? "");

export function useLanguage() {
  const [language, setLanguage] = useState(() => {
    try { const saved = localStorage.getItem(languageKey); return voices[saved] ? saved : "en"; } catch { return "en"; }
  });
  // Keep an open dialog and the page behind it in the same language.
  useEffect(() => {
    const follow = (event) => setLanguage(event.detail);
    window.addEventListener(languageKey, follow);
    return () => window.removeEventListener(languageKey, follow);
  }, []);
  return [language, (value) => {
    try { localStorage.setItem(languageKey, value); } catch { /* This visit still uses it. */ }
    window.dispatchEvent(new CustomEvent(languageKey, { detail: value }));
  }];
}

export function speak(text, language, { queue = false } = {}) {
  const synth = window.speechSynthesis;
  if (!synth) return false;
  const known = synth.getVoices();
  const voice = known.find((item) => item.lang.replace("_", "-").toLowerCase().startsWith(language));
  // Some phones list voices late. A known list without this language means it would be read wrongly.
  if (known.length && !voice) return false;
  const speech = new SpeechSynthesisUtterance(text);
  speech.lang = voices[language][1];
  if (voice) speech.voice = voice;
  if (!queue) synth.cancel();
  synth.speak(speech);
  return true;
}

export function LanguagePicker({ value, onChange }) {
  return <div className="qr-languages" role="group" aria-label="Language">{Object.entries(voices).map(([key, [name]]) =>
    <button type="button" key={key} lang={key} aria-pressed={value === key} onClick={() => onChange(key)}>{name}</button>)}</div>;
}
