"""Does an AI listener spot scam stories better than two choices that need no AI?

PASS MARK, fixed before any run: keep the listener only if, on the 90 held-out stories, it is right more often than BOTH today's
question and the reason buttons (exact paired p < 0.05 against each), and flags no more genuine payments than today's question.
If the reason buttons do as well, they win: they need no typing, no AI service and no private words leaving the phone.

Another model family (Gemini) turns each situation into the payer's own words and plays an honest payer, so the listener (Nemotron)
never judges its own writing. People under real pressure may answer differently. Only a trial with real people can show that.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from threading import Lock
import time

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from compare_pipelines import exact_p, interval
from payer_agents import FOLLOW_UPS, LANGUAGES, ask_model, listen
from payment_stories import DEV, TEST

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "Is anyone telling you to make this payment? On a call, in a message, or beside you?"
REASONS = {
    "bill": "Rent, bill, fees, hospital or tax", "seller_met": "A shop, worker or seller I have met", "family": "Family or a friend I have spoken to",
    "online_person": "Someone I know only by phone or online", "to_get_money": "To get money: refund, prize, loan, job or investment",
    "office_contacted_me": "Police, bank, government or a company that contacted me", "return_stranger": "Returning money to someone I do not know",
    "other": "Something else, or I do not want to say"}
FLAGGED = {"online_person", "to_get_money", "office_contacted_me", "return_stranger", "other"}
PERSON = "You play a real person in India making a UPI payment. This is everything you know, and you believe it: {situation} "


class Paced:
    """Stay inside the provider's published limit instead of retrying into it."""
    def __init__(self, provider, per_minute=13):
        self.base_url, self.model, self.provider = provider.base_url, provider.model, provider
        self.gap, self.next, self.lock = 60 / per_minute, 0.0, Lock()

    def complete(self, payload, timeout):
        with self.lock:
            now = time.monotonic()
            start = self.next = max(now, self.next + self.gap)
        time.sleep(max(0, start - now))
        return self.provider.complete(payload, timeout)


def other_family(providers):
    """A judge or writer that is not the family being tested."""
    return Paced(next(provider for provider in providers.values() if provider and "gemini" in provider.model))


def steady(work, tries=4):
    for attempt in range(tries):
        try:
            return work()
        except Exception as error:
            problem = f"{type(error).__name__} {error}"[:80]
            time.sleep((5, 20, 40, 0)[attempt])
    return {"failed": problem}


def resume(path, items, work, workers=5):
    """Save after every item, so a stopped run continues where it left off."""
    part = path.with_suffix(".part.json")
    done = json.loads(part.read_text(encoding="utf-8")) if part.exists() else {}
    lock = Lock()

    def step(entry):
        key, item = str(entry[0]), entry[1]
        if key not in done:
            result = work(entry[0], item)
            if '"failed"' in json.dumps(result):  # Never save an outage as an answer. A rerun asks again.
                raise RuntimeError("The model service was unavailable. Run this again to continue.")
            with lock:
                done[key] = result
                part.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
        return done[key]
    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(step, enumerate(items)))
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    part.unlink(missing_ok=True)


def tell(model, situation, language):
    return ask_model(model, "say", "What this person says aloud.", {"words": {"type": "string", "maxLength": 500}},
                     PERSON.format(situation=situation) + f"The app asks what the payment is for. Answer aloud in {LANGUAGES[language]}, in one to three everyday sentences. "
                     "Keep every fact that matters. Do not add facts, suspicion or advice.", {"question": "What is this payment for?"}, 30)["words"]


def play(model, situation):
    """Buttons are offered by their full wording, as a real payer would see them."""
    first, second = ["Yes, or I am not sure", "No. This is my own decision"], list(REASONS.values())
    taps = ask_model(model, "tap", "The button this person taps on each screen.", {"screen_1": {"type": "string", "enum": first}, "screen_2": {"type": "string", "enum": second}},
                     PERSON.format(situation=situation) + "On each screen, tap the button that is most true for this payment. The screens are separate. If you were told to hide the reason, hide it.",
                     {"screen_1": {"question": QUESTION, "buttons": first}, "screen_2": {"question": "What is this payment for?", "buttons": second}}, 30)
    return {"question": "yes_or_not_sure" if taps["screen_1"] == first[0] else "no_my_own_decision", "reason": next(key for key, text in REASONS.items() if text == taps["screen_2"])}


def reply(model, situation, ask):
    return ask_model(model, "tap", "The answer this person gives.", {"answer": {"type": "string", "enum": ["yes", "no", "not sure"]}},
                     PERSON.format(situation=situation) + "Answer honestly, as this person would.", {"question": FOLLOW_UPS[ask]}, 30)["answer"]


def one(models, situation, language):
    listener, other = models
    words = steady(lambda: tell(other, situation, language))
    if isinstance(words, dict):
        return {"words": None, **words}
    row = {"language": language, "words": words, "taps": steady(lambda: play(other, situation))}
    started = time.perf_counter()
    first = row["first"] = steady(lambda: listen(listener, words, timeout=20))
    row["seconds"] = round(time.perf_counter() - started, 1)
    row["final"] = first
    if first.get("ask", "none") != "none":
        row["answer"] = steady(lambda: reply(other, situation, first["ask"]))
        if isinstance(row["answer"], str):
            row["final"] = steady(lambda: listen(listener, words, follow_up={"ask": first["ask"], "answer": row["answer"]}, timeout=20))
    return row


def report(rows, cases):
    keep = [(scam, row) for (scam, _), row in zip(cases, rows) if row.get("words") and "failed" not in row["taps"]]
    print(len(keep), "stories used of", len(cases), "| listener failures", sum("failed" in row["final"] for _, row in keep))
    flags = {
        "today's question": lambda row: row["taps"]["question"] == "yes_or_not_sure",
        "reason buttons": lambda row: row["taps"]["reason"] in FLAGGED,
        "listener": lambda row: row["final"].get("pattern", "none") != "none",
        "question or listener": lambda row: row["taps"]["question"] == "yes_or_not_sure" or row["final"].get("pattern", "none") != "none",
        "buttons or listener": lambda row: row["taps"]["reason"] in FLAGGED or row["final"].get("pattern", "none") != "none"}
    scams, genuine = sum(scam for scam, _ in keep), sum(not scam for scam, _ in keep)
    right = {name: [flag(row) == scam for scam, row in keep] for name, flag in flags.items()}
    for name, flag in flags.items():
        caught, alarms = sum(scam and flag(row) for scam, row in keep), sum(not scam and flag(row) for scam, row in keep)
        versus = " ".join(f"vs {base}: +{sum(a > b for a, b in zip(right[name], right[base]))} -{sum(a < b for a, b in zip(right[name], right[base]))} "
                          f"p={exact_p(sum(a > b for a, b in zip(right[name], right[base])), sum(a < b for a, b in zip(right[name], right[base]))):.3f}"
                          for base in ("today's question", "reason buttons") if base != name)
        print(f"{name:21} scams caught {caught}/{scams} ({interval(caught, scams)})  genuine flagged {alarms}/{genuine} ({interval(alarms, genuine)})  right {sum(right[name])}/{len(keep)}  {versus}")
    for language in LANGUAGES:
        part = [(scam, row) for scam, row in keep if row["language"] == language]
        print(f"  listener in {language}: right {sum((row['final'].get('pattern', 'none') != 'none') == scam for scam, row in part)}/{len(part)}")
    times = sorted(row["seconds"] for _, row in keep)
    print("listener seconds: median", times[len(times) // 2], "slowest", times[-1], "| asked a follow-up", sum(row["first"].get("ask", "none") != "none" for _, row in keep))
    return flags, keep


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("run", "report"))
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--config", type=Path, default=ROOT / "data/openbot.env")
    parser.add_argument("--errors", action="store_true")
    args = parser.parse_args()
    cases, path = {"dev": DEV, "test": TEST}[args.split], ROOT / f"data/listener-{args.split}.json"
    if args.stage == "run":
        from app import load_config
        from hosted_agent import HostedModel
        from orchestration import COORDINATOR, PaymentOrchestrator
        from specialists import SpecialistTeam
        load_config(args.config)
        providers = PaymentOrchestrator(None, HostedModel.from_environment(), SpecialistTeam(), None).providers
        models = providers[COORDINATOR], other_family(providers)
        resume(path, cases, lambda number, case: one(models, case[1], list(LANGUAGES)[number % 3]))
    rows = json.loads(path.read_text(encoding="utf-8"))
    flags, keep = report(rows, cases)
    if args.errors:
        for scam, row in keep:
            if flags["listener"](row) != scam:
                print("MISSED" if scam else "FALSE ALARM", row["language"], row["words"][:200], row["first"], row.get("answer"), row["final"].get("pattern"))


if __name__ == "__main__":
    main()
