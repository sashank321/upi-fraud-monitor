import { cleanAddress } from "./code.mjs";

const KEY = "counter-check-v1";
const LIMIT = 12;
const KEEP_DAYS = 60;
export const today = (when = Date.now()) => {
  const date = new Date(when);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
};
const blank = () => ({ codes: [], checks: [], language: "" });

export function load(storage) {
  try {
    const data = JSON.parse(storage.getItem(KEY));
    if (!data || !Array.isArray(data.codes)) return blank();
    const codes = data.codes.filter((item) => item && cleanAddress(item.address) === item.address)
      .map((item) => ({ address: item.address, name: String(item.name || "").slice(0, 100), savedAt: Number(item.savedAt) || 0 }));
    const checks = (Array.isArray(data.checks) ? data.checks : []).filter((item) => item && Number.isFinite(item.at) && typeof item.good === "boolean");
    return { codes, checks, language: typeof data.language === "string" ? data.language : "" };
  } catch {
    return blank();
  }
}

export function save(storage, data) {
  try { storage.setItem(KEY, JSON.stringify(data)); return true; } catch { return false; }
}

export function addCode(data, code, now = Date.now()) {
  if (data.codes.some((item) => item.address === code.address) || data.codes.length >= LIMIT) return data;
  return { ...data, codes: [...data.codes, { address: code.address, name: (code.name || "").slice(0, 100), savedAt: now }] };
}

export const removeCode = (data, address) => ({ ...data, codes: data.codes.filter((item) => item.address !== address) });

export function addCheck(data, result, now = Date.now()) {
  const checks = data.checks.filter((item) => item.at > now - KEEP_DAYS * 86400000 && item.at <= now);
  return { ...data, checks: [...checks, { at: now, good: result.verdict === "good", address: result.address || "" }] };
}

/* Today is safe only when a saved code was seen and no wrong code came after the last good one. */
export function dayStatus(data, now = Date.now()) {
  const checks = data.checks.filter((item) => today(item.at) === today(now));
  const last = checks.at(-1);
  const saved = new Set(data.codes.map((item) => item.address));
  const seen = new Set(checks.filter((item) => item.good && saved.has(item.address)).map((item) => item.address));
  return { state: !last ? "due" : !last.good ? "danger" : seen.size ? "done" : "due", seen: seen.size, total: saved.size };
}

/* Opens the phone's calendar with a daily reminder. It carries no shop details. */
export function reminderLink(title, now = Date.now()) {
  const tomorrow = new Date(now);
  tomorrow.setDate(tomorrow.getDate() + 1);
  const day = today(tomorrow.getTime()).replaceAll("-", "");
  return "https://calendar.google.com/calendar/render?" + new URLSearchParams({ action: "TEMPLATE", text: title,
    dates: `${day}T080000/${day}T081000`, ctz: "Asia/Kolkata", recur: "RRULE:FREQ=DAILY" });
}

export const lastDays = (data, count = 7, now = Date.now()) => Array.from({ length: count }, (_, index) => {
  const date = new Date(now);
  date.setHours(12, 0, 0, 0);
  date.setDate(date.getDate() - (count - 1 - index));
  const checks = data.checks.filter((item) => today(item.at) === today(date.getTime()));
  return { day: today(date.getTime()), state: !checks.length ? "none" : checks.some((item) => !item.good) ? "danger" : "done" };
});
