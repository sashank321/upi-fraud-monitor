"""Does an AI explainer beat fixed sentences for the payer, and the coordinator's summary or a fixed note for the bank?

PASS MARK, fixed before any run. The explainer must state no wrong number and leave out no danger fact in any case. Then a judge from
another model family, shown each pair in both orders without names, must prefer it more often than chance (exact p < 0.05).
Fixed sentences are instant, free, already worded by people and cannot invent anything, so a tie goes to them.

Uses the 80 unseen payments with a phone or recipient concern from compare_evidence.py. All are returned by the fixed rules.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from compare_listener import other_family, resume, steady
from compare_pipelines import exact_p
from compare_single_reviewer import cases
from payer_agents import LANGUAGES, ask_model, explain
from payer_checks import bank_note, payer_facts

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "data/explainer.json"
JARGON = re.compile(r"(?i)paise|danger area|advocate|coordinator|specialist|\bpanel\b|[a-z]+_[a-z]+")
RENDER = """import { payerWords } from './web/payer-words.mjs';
const input = JSON.parse(await new Promise((done) => { let text = ''; process.stdin.on('data', (part) => text += part).on('end', () => done(text)); }));
const fill = (text, values) => text.replace(/\\{(\\w+)\\}/g, (_, key) => values[key] ?? '');
const money = (paise) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' }).format(paise / 100).replace(/\\.00$/, '');
process.stdout.write(JSON.stringify(input.map(({ facts, language }) => { const words = payerWords[language];
  return [...facts.filter((fact) => fact.code !== 'first_payment').map((fact) => fill(words[fact.code] || '', { ...fact, usual: fact.usual ? money(fact.usual) : '' })), words.safe, words.doubt].join(' '); })));"""


def plain_facts(case):
    history, context = case["sender_history"], case["context"]
    usual = history["recipient_median_paise"] or history["median_paise"]
    return {"amount_rupees": case["amount"] / 100, "usual_amount_rupees": usual / 100 if usual else None,
            "times_usual": round(case["amount"] / usual, 1) if usual else None, "earlier_payments_to_this_person": history["recipient_prior_payments"],
            "scam_reports_in_90_days": context["recipient_account"]["scam_reports_90d"], "recipient_account_age_days": context["recipient_account"]["age_days"],
            "phone_used_before": context["device"]["recognised"]}


def problems(text, facts, danger):
    """Wrong numbers and missing danger facts, checked by code."""
    # Rounding, whole years and the time windows named in the evidence are correct in every text.
    known = [value for value in facts.values() if type(value) in (int, float)]
    allowed = {0.0, 1.0, 2.0, 3.0, 10.0, 24.0, 30.0, 90.0, 1930.0} | {float(change(value)) for value in known for change in (float, round, int, lambda v: round(v, 1))}
    allowed |= {float(facts["recipient_account_age_days"] // 365), float(round(facts["recipient_account_age_days"] / 365, 1))}
    numbers = [float(value.replace(",", "")) for value in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]
    found = [f"wrong number {value:g}" for value in numbers if value not in allowed]
    words = {1: r"\bone\b|एक|ఒక", 2: r"\btwo\b|दो|ఇద్ద|రెండు", 3: r"\bthree\b|तीन|ముగ్గు|మూడు", 4: r"\bfour\b|चार|నలుగు|నాలుగు"}
    if danger["reports"] and danger["reports"] not in numbers and not re.search("(?i)" + words[danger["reports"]] + r"|report|शिकायत|ठग|ఫిర్యాదు|మోస", text):
        found.append("left out scam reports")
    if danger["young"] and facts["recipient_account_age_days"] not in numbers and not re.search(r"(?i)\bnew(ly)?\b|recent|नया|नए|हाल|కొత్త|ఇటీవల", text):
        found.append("left out new account")
    if danger["device"] and not re.search(r"(?i)phone|device|फ़ोन|फोन|मोबाइल|ఫోన్|మొబైల్", text):
        found.append("left out new phone")
    return found


def judge(model, row, order):
    """One request compares the two payer texts and ranks the three bank notes, without saying where any came from."""
    payer = [row["new"]["payer_text"], row["payer_fixed"]][::order]
    names = ["new", "coordinator", "fixed"][::order]
    notes = {"new": row["new"]["bank_note"], "coordinator": row["bank_coordinator"], "fixed": row["bank_fixed"]}
    letters = dict(zip("ABC", names))
    fields = {"payer": {"type": "string", "enum": ["first", "second", "same"]}, "bank_best": {"type": "string", "enum": list("ABC")}, "bank_worst": {"type": "string", "enum": list("ABC")}}
    answer = ask_model(model, "choose", "Your choices.", fields,
                       "An Indian payment app returned a payment. Judge texts that explain why, only against the facts. "
                       f"payer: choose the text that a payer with little schooling who reads {LANGUAGES[row['language']]} would understand and use more easily. "
                       "bank_best and bank_worst: choose the notes that help a busy bank worker most and least. Mark a text down if it says anything the facts do not support "
                       "or leaves out why the payment was returned. Length alone is not a reason.",
                       {"facts": row["facts"], "payer": dict(zip(("first", "second"), payer)), "bank": {letter: notes[name] for letter, name in letters.items()}}, 30)
    picked = {"first": ["new", "fixed"][::order][0], "second": ["new", "fixed"][::order][1], "same": "same"}[answer["payer"]]
    rank = {name: 1 for name in names} | {letters[answer["bank_worst"]]: 0} | {letters[answer["bank_best"]]: 2}
    return {"payer": picked, "bank": rank}


def agreed(pair, one, two):
    """A text wins only if it is preferred in both orders."""
    first, second = pair
    if pair == ("new", "payer"):
        choices = {one["payer"], two["payer"]}
        return "first" if choices == {"new"} else "second" if choices == {"fixed"} else "neither"
    better = [answer["bank"][first] - answer["bank"][second] for answer in (one, two)]
    return "first" if min(better) > 0 else "second" if max(better) < 0 else "neither"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("run", "report"))
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.stage == "run":
        from app import load_config
        from hosted_agent import HostedModel
        from orchestration import COORDINATOR, PaymentOrchestrator
        from specialists import SpecialistTeam
        load_config(ROOT / "data/openbot.env")
        providers = PaymentOrchestrator(None, HostedModel.from_environment(), SpecialistTeam(), None).providers
        writer, other = providers["policy-explainer"], other_family(providers)
        rows = []
        for split in ("test", "rerun"):
            saved = json.loads((ROOT / f"data/evidence-{split}.json").read_text(encoding="utf-8"))
            for key, case in cases(split):
                if saved[key]["concerns"] and "votes" in saved[key]:
                    account = case["context"]["recipient_account"]
                    first = case["sender_history"]["first_payment_to_recipient"]
                    rows.append({"facts": plain_facts(case), "codes": payer_facts(case, case["amount"]), "language": list(LANGUAGES)[len(rows) % 3],
                                 "danger": {"reports": account["scam_reports_90d"], "young": first and account["age_days"] < 30, "device": not case["context"]["device"]["recognised"]},
                                 "bank_fixed": bank_note(case), "bank_coordinator": saved[key]["summaries"]["coordinator"]})
        rows = rows[:args.limit]
        fixed = json.loads(subprocess.run(["node", "--input-type=module", "-e", RENDER], cwd=ROOT, input=json.dumps([{"facts": r["codes"], "language": r["language"]} for r in rows]),
                                          capture_output=True, text=True, encoding="utf-8", check=True).stdout)

        def work(number, item):
            row, text = item
            new = steady(lambda: explain(writer, row["facts"], "returned", row["language"], timeout=25))
            row.update(payer_fixed=text, new=new)
            if "failed" not in new:
                if number % 2 == 0:  # The judge reads every second payment, in both orders.
                    row["judged"] = [steady(lambda: judge(other, row, order)) for order in (1, -1)]
            return row
        resume(PATH, list(zip(rows, fixed)), work)
    rows = json.loads(PATH.read_text(encoding="utf-8"))
    good = [row for row in rows if "failed" not in row["new"]]
    print(len(rows), "payments, explainer unavailable", len(rows) - len(good))
    for name, text in (("AI payer text", lambda r: r["new"]["payer_text"]), ("fixed payer text", lambda r: r["payer_fixed"]), ("AI bank note", lambda r: r["new"]["bank_note"]),
                       ("fixed bank note", lambda r: r["bank_fixed"]), ("coordinator summary", lambda r: r["bank_coordinator"])):
        found = [problems(text(row), row["facts"], row["danger"]) for row in good]
        print(f"{name:20} with a wrong number {sum(any('wrong' in p for p in f) for f in found):2}  missing a danger fact {sum(any('left' in p for p in f) for f in found):2}  "
              f"internal words {sum(bool(JARGON.search(text(row))) for row in good):2}  median words {sorted(len(text(row).split()) for row in good)[len(good) // 2]}")
    judged = [row["judged"] for row in good if "judged" in row]
    for name, pair in (("AI payer text over fixed text", ("new", "payer")), ("AI bank note over coordinator", ("new", "coordinator")),
                       ("AI bank note over fixed note", ("new", "fixed")), ("Fixed bank note over coordinator", ("fixed", "coordinator"))):
        results = [agreed(pair, *answers) for answers in judged]
        wins, losses = results.count("first"), results.count("second")
        print(f"{name:33} preferred {wins}, other {losses}, no clear choice {len(results) - wins - losses}, p={exact_p(wins, losses):.3f}")
    for row in good:
        found = problems(row["new"]["payer_text"], row["facts"], row["danger"]) + [f"bank: {p}" for p in problems(row["new"]["bank_note"], row["facts"], row["danger"])]
        if found:
            print("AI problem", row["language"], found, "|", row["new"]["payer_text"][:230])
    for row in good[:2]:
        print(json.dumps({"language": row["language"], "AI": row["new"], "fixed": row["payer_fixed"], "bank_fixed": row["bank_fixed"], "coordinator": row["bank_coordinator"][:200]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
