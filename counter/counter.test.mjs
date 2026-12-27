import assert from "node:assert/strict";
import { test } from "node:test";
import { practiceWords, round, stories } from "../web/practice-stories.mjs";
import { crc16, judge, readCode } from "./code.mjs";
import { addCheck, addCode, dayStatus, lastDays, load, reminderLink, removeCode, save } from "./store.mjs";

const reason = (text) => { try { readCode(text); return "accepted"; } catch (error) { return error.reason; } };
const field = (tag, value) => tag + String(value.length).padStart(2, "0") + value;
const bharat = (...templates) => {
  const body = field("00", "01") + field("01", "11") + field("02", "4000000000000000") + templates.join("") + field("52", "5411")
    + field("53", "356") + field("58", "IN") + field("59", "LAKSHMI STORES") + field("60", "HYDERABAD") + "6304";
  return body + crc16(body);
};
const upiTemplate = (address) => field("26", field("00", "A000000524") + field("01", address));

test("reads the shapes that payment apps print", () => {
  // Invented IDs in the general style of merchant codes.
  for (const [text, address, name] of [
    ["upi://pay?pa=lakshmi@okbank&pn=Lakshmi%20Stores", "lakshmi@okbank", "Lakshmi Stores"],
    ["upi://pay?pa=Q000000001@ybl&pn=PhonePeMerchant&mc=0000&mode=02&purpose=00", "q000000001@ybl", "PhonePeMerchant"],
    ["upi://pay?pa=paytmqr0000000001@paytm&pn=Paytm+Merchant&paytmqr=0000000001", "paytmqr0000000001@paytm", "Paytm Merchant"],
    ["UPI://PAY/?PN=100% Pure Milk&PA=Milk.Shop-1@Upi&sign=MEUCIQ==", "milk.shop-1@upi", "100% Pure Milk"],
    ["  upi://pay?pa=a%40b1&cu=INR&&am=\n", "a@b1", ""],
    [bharat(upiTemplate("lakshmi@okbank")), "lakshmi@okbank", "LAKSHMI STORES"],
    [bharat(field("27", field("00", "OTHER") + field("01", "x@y1")), upiTemplate("lakshmi@okbank")), "lakshmi@okbank", "LAKSHMI STORES"],
  ]) {
    const code = readCode(text);
    assert.deepEqual([code.address, code.name], [address, name]);
  }
  assert.equal(crc16("123456789"), "29B1");
  assert.equal(readCode("upi://pay?pa=a@b1&am=50.5").amount, 50.5);
});

test("refuses unsafe, damaged and unsupported codes", () => {
  for (const [text, expected] of [
    ["", "damaged"], [null, "damaged"], ["upi://pay?pa=a\u0000@b1", "damaged"], ["x".repeat(2001), "damaged"], ["upi://pay", "damaged"],
    ["upi://pay?pn=Lakshmi", "damaged"], ["upi://pay?pa=l\u0430kshmi@okbank", "damaged"], ["https://pay.example/lakshmi@okbank", "website"],
    ["upi://collect?pa=lakshmi@okbank&am=5000", "approval"], ["upi://mandate?pa=lakshmi@okbank", "approval"],
    ["upi://pay?pa=lakshmi@okbank&pa=thief@okbank", "conflict"], ["upi://pay?pa=lakshmi@okbank&PA=thief@okbank", "conflict"],
    ["WIFI:S:shop;;", "unsupported"], ["lakshmi@okbank", "unsupported"], [bharat(), "unsupported"],
    [bharat(upiTemplate("lakshmi@okbank")).slice(0, -1) + "Z", "damaged"], [bharat(upiTemplate("lakshmi@okbank")).replace("lakshmi", "thiefff"), "damaged"],
    [bharat(upiTemplate("a@b1"), upiTemplate("c@d1").replace(/^26/, "27")), "conflict"], ["000201", "damaged"],
  ]) assert.equal(reason(text), expected, JSON.stringify(text));
});

test("one wrong code outweighs any number of right ones", () => {
  const saved = [{ address: "lakshmi@okbank" }, { address: "q1@ybl" }];
  const good = "upi://pay?pa=LAKSHMI@okbank&pn=Anything";
  const fake = "upi://pay?pa=thief@okbank&pn=Lakshmi%20Stores";
  assert.equal(judge([good], saved).verdict, "good");
  assert.deepEqual([judge([good, fake], saved).verdict, judge([good, fake], saved).address], ["bad", "thief@okbank"]);
  assert.equal(judge([good, "WIFI:x"], saved).verdict, "unclear");
  assert.equal(judge(["https://a.example"], saved).verdict, "bad");
  assert.equal(judge([good], []).verdict, "bad");
  assert.equal(judge([], saved), null);
});

test("a day is safe only after a good check with no later danger", () => {
  const noon = new Date(2026, 11, 27, 12).getTime();
  let data = addCode(addCode(load({ getItem: () => null }), { address: "a@b1", name: "A" }), { address: "c@d1", name: "C" });
  assert.equal(addCode(data, { address: "a@b1" }), data);
  assert.deepEqual(dayStatus(data, noon), { state: "due", seen: 0, total: 2 });
  data = addCheck(data, { verdict: "good", address: "a@b1" }, noon);
  assert.deepEqual(dayStatus(data, noon), { state: "done", seen: 1, total: 2 });
  data = addCheck(data, { verdict: "bad", address: "thief@b1" }, noon + 1);
  assert.equal(dayStatus(data, noon).state, "danger");
  data = addCheck(data, { verdict: "good", address: "c@d1" }, noon + 2);
  assert.deepEqual(dayStatus(data, noon), { state: "done", seen: 2, total: 2 });
  assert.equal(dayStatus(data, noon + 86400000).state, "due");
  assert.deepEqual(lastDays(data, 2, noon + 86400000).map((item) => item.state), ["danger", "none"]);
  assert.equal(dayStatus(removeCode(data, "a@b1"), noon).seen, 1);
  assert.equal(addCheck(data, { verdict: "good", address: "a@b1" }, noon + 90 * 86400000).checks.length, 1);
});

test("the reminder starts tomorrow, even across a year end, and holds no shop details", () => {
  const link = new URL(reminderLink("Check & scan", new Date(2026, 11, 31, 22).getTime()));
  assert.equal(link.host, "calendar.google.com");
  assert.equal(link.searchParams.get("dates"), "20270101T080000/20270101T081000");
  assert.equal(link.searchParams.get("text"), "Check & scan");
  assert.equal([...link.searchParams.keys()].sort().join(), "action,ctz,dates,recur,text");
});

test("damaged or missing storage never crashes the shopkeeper's screen", () => {
  for (const value of [null, "", "{", "[]", "5", '{"codes":5}', '{"codes":[null,{"address":"BAD"},{"address":"a@b1"}],"checks":[null,{"at":"x"}]}']) {
    const data = load({ getItem: () => value });
    assert(data.codes.every((item) => item.address === "a@b1") && Array.isArray(data.checks));
  }
  assert.deepEqual(load({ getItem() { throw new Error("blocked"); } }).codes, []);
  assert.equal(save({ setItem() { throw new Error("full"); } }, {}), false);
});

test("practice is balanced, complete in each language and gives nothing away by order", () => {
  assert.equal(stories.filter((item) => item.scam).length, stories.length / 2);
  for (const item of stories) for (const language of ["en", "hi", "te"]) for (const part of ["story", "right", "wrong", "why"]) assert.ok(item[language][part].length > 2, `${item.id} ${language} ${part}`);
  assert.deepEqual(Object.keys(practiceWords.hi), Object.keys(practiceWords.en));
  assert.deepEqual(Object.keys(practiceWords.te), Object.keys(practiceWords.en));
  const first = new Map();
  let flipped = 0;
  for (let i = 0; i < 1200; i += 1) {
    const cards = round();
    assert.equal(new Set(cards.map((card) => card.story.id)).size, stories.length);
    first.set(cards[0].story.id, (first.get(cards[0].story.id) || 0) + 1);
    flipped += cards.filter((card) => card.flip).length;
  }
  assert.ok([...first.values()].every((count) => count > 130 && count < 280));
  assert.ok(Math.abs(flipped / 7200 - .5) < .04);
});
