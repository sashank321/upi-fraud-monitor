// Reads the account behind a payment QR code. Nothing here uses the network.
const ADDRESS = /^[a-z0-9][a-z0-9._-]{0,254}@[a-z0-9][a-z0-9.-]{1,63}$/;
export class CodeError extends Error {
  constructor(reason) { super(reason); this.reason = reason; }
}
const fail = (reason) => { throw new CodeError(reason); };

export function cleanAddress(text) {
  const address = String(text ?? "").trim().toLowerCase();
  return ADDRESS.test(address) ? address : null;
}

function decodePart(text) {
  try { return decodeURIComponent(text.replace(/\+/g, " ")); } catch { return text; } // Some printed codes leave a bare % in the name.
}

function readUpi(text) {
  const [, action, query = ""] = text.match(/^upi:\/\/([^/?#]*)\/?(?:\?([^#]*))?$/i) || fail("damaged");
  if (action.toLowerCase() !== "pay") fail("approval");
  const values = new Map();
  for (const part of query.split("&")) {
    if (!part) continue;
    const split = part.indexOf("=");
    const key = decodePart(split < 0 ? part : part.slice(0, split)).trim().toLowerCase();
    // A repeated field could show one account and pay another.
    if (["pa", "pn", "am"].includes(key) && values.has(key)) fail("conflict");
    values.set(key, split < 0 ? "" : decodePart(part.slice(split + 1)).trim());
  }
  return { address: cleanAddress(values.get("pa")) || fail("damaged"), name: values.get("pn") || "", amount: Number(values.get("am")) || 0 };
}

export function crc16(text) {
  let crc = 0xffff;
  for (const byte of new TextEncoder().encode(text)) {
    crc ^= byte << 8;
    for (let bit = 0; bit < 8; bit += 1) crc = (crc & 0x8000 ? (crc << 1) ^ 0x1021 : crc << 1) & 0xffff;
  }
  return crc.toString(16).toUpperCase().padStart(4, "0");
}

function fields(text) {
  const found = new Map();
  for (let at = 0; at < text.length;) {
    const head = text.slice(at, at + 4);
    const size = Number(head.slice(2));
    if (!/^\d{4}$/.test(head) || at + 4 + size > text.length || found.has(head.slice(0, 2))) fail("damaged");
    found.set(head.slice(0, 2), text.slice(at + 4, at + 4 + size));
    at += 4 + size;
  }
  return found;
}

// Bharat QR carries card and UPI details in one code. UPI sits in a merchant template marked A000000524.
function readBharat(text) {
  if (!/6304[0-9A-Fa-f]{4}$/.test(text) || crc16(text.slice(0, -4)) !== text.slice(-4).toUpperCase()) fail("damaged");
  const top = fields(text);
  const addresses = [];
  for (const [tag, value] of top) {
    if (Number(tag) < 26 || Number(tag) > 51) continue;
    let inner;
    try { inner = fields(value); } catch { continue; }
    if ((inner.get("00") || "").toUpperCase() !== "A000000524") continue;
    const address = cleanAddress(inner.get("01"));
    if (address) addresses.push(address);
  }
  if (!addresses.length) fail("unsupported");
  if (new Set(addresses).size > 1) fail("conflict");
  return { address: addresses[0], name: top.get("59") || "", amount: Number(top.get("54")) || 0 };
}

export function readCode(raw) {
  const text = String(raw ?? "").trim();
  if (!text || text.length > 2000 || /[\u0000-\u001f\u007f]/.test(text)) fail("damaged");
  if (/^https?:/i.test(text)) fail("website");
  if (/^upi:/i.test(text)) return readUpi(text);
  if (/^000201/.test(text)) return readBharat(text);
  return fail("unsupported");
}

/* One frame can show several codes. A single wrong one matters more than the right ones. */
export function judge(texts, saved) {
  const known = new Map(saved.map((item) => [item.address, item]));
  const results = [...new Set(texts)].map((text) => {
    try {
      const code = readCode(text);
      return known.has(code.address) ? { verdict: "good", ...code } : { verdict: "bad", reason: "stranger", ...code };
    } catch (error) {
      if (!(error instanceof CodeError)) throw error;
      return { verdict: ["unsupported", "damaged"].includes(error.reason) ? "unclear" : "bad", reason: error.reason };
    }
  });
  return results.find((item) => item.verdict === "bad") || results.find((item) => item.verdict === "unclear") || results[0] || null;
}
