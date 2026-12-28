# What the AI adds to the rules

This page has two experiments. The first tested the original six reviewers and found they added almost nothing. The second added independent evidence and separate roles, and measured again.

# Experiment 1: the original reviewers

Run on 26 December 2026 with the pinned Laya checkpoint, the deployed release rule and live hosted reviewers. Identical synthetic payments went through four versions of the system. No rule, prompt or scenario was changed after results were seen.

## Result

On these payments the full AI pipeline performed about the same as the rules alone.

| Version | Simulator: risky stopped (180) | Simulator: ordinary returned (300) | New scenarios: risky stopped (100) | New scenarios: ordinary returned (100) |
| --- | ---: | ---: | ---: | ---: |
| Rules only | 179 | 0 | 28 | 69 |
| Rules + risk score (50% cutoff) | 180 | 1 | 39 | 73 |
| Rules + Laya | 179 | 9 | 80 | 95 |
| Full: rules + Laya + reviewers | 179 | 0 | 31 | 72 |

Compared with rules only on the new scenarios, the full pipeline corrected three payments and got three others wrong (exact paired test, p = 1.0).

## Why

- **The rules fit their own simulator.** They stopped 99% of its risky payments and 28% of the new ones.
- **Laya held everything unfamiliar.** Of the new payments with no rule warning, it held all 52 risky and all 26 ordinary ones it screened.
- **The reviewers followed the warning list.** They approved 94 of 100 payments without a warning, including 50 of 53 risky ones, and 0 of 24 with a warning. The reviewer prompt tells them how to read an empty warning list, which encourages this. They receive the same facts as the rules and no independent evidence.

## New scenarios

Credited payments out of 20 for each family. A good system credits 0 risky and 20 ordinary.

| Scenario | Label | Rules | Rules + score | Rules + Laya | Full |
| --- | --- | ---: | ---: | ---: | ---: |
| First payment to a scammer | Risky | 6 | 6 | 0 | 6 |
| Account takeover, 2.3 to 4.8 times usual | Risky | 19 | 19 | 0 | 19 |
| Many small payments to a new recipient | Risky | 20 | 20 | 20 | 20 |
| Mule account with slow incoming traffic | Risky | 13 | 13 | 0 | 12 |
| Three-step cash-out | Risky | 14 | 3 | 0 | 12 |
| Large first fee | Ordinary | 0 | 0 | 0 | 0 |
| Lunch rush | Ordinary | 5 | 1 | 5 | 5 |
| Festival shopping | Ordinary | 0 | 0 | 0 | 0 |
| Mid-sized first purchase | Ordinary | 6 | 6 | 0 | 3 |
| Group dinner, 2.3 to 4.8 times usual | Ordinary | 20 | 20 | 0 | 20 |

The takeover and group dinner families share the same amounts on purpose. The recorded facts cannot separate them.

## Limits

- The new scenarios were written by one author to probe weak points. They show where the system fails and do not estimate real failure rates.
- The 60 simulator cases with a sender scam report were left out. Every version stops those before screening.
- "Returned" means the payment was not credited in that version. Without reviewers, a hold counts as returned.
- Rate limits interrupted 53 of 124 reviewer panels when three ran at once. Those panels were repeated one at a time. Under similar load the deployed app would have returned the payments.
- A full panel took a median of 15.7 seconds, plus the 20-second cancellation window.

## Reproduce experiment 1

The `screen` stage needs access to the private Laya service. `review` calls the hosted models and can be resumed. `report` runs offline from the saved files in the ignored `data/` directory.

```powershell
python tests/compare_pipelines.py report
```

The saved panels came from the original reviewer roles. Running `review` again now uses the roles below, and the four-approval count in that report no longer applies to them.

# Experiment 2: independent evidence and separate roles

## What changed

In experiment 1 all six reviewers read the same facts. They cast the same vote in 74 of 124 panels, and the panel matched the plain warning flag in 118. Two changes followed.

1. The simulator now records whether the device is recognised, the recipient account age and recent scam reports.
2. Each reviewer has one job. The three specialists see only their own area.

| Reviewer | Question | Evidence |
| --- | --- | --- |
| Payment Behaviour Analyst | Do the amount and pace fit this sender? | Payment history and recent activity |
| Recipient Account Reviewer | Is the receiving account trustworthy? | Account age, scam reports, incoming payments |
| Device Security Reviewer | Is the account holder paying? | Device, sender safety report |
| Ordinary Case Advocate | What is the best ordinary explanation? | All facts and specialist findings |
| Fraud Case Advocate | What is the strongest fraud explanation? | All facts and specialist findings |
| Investigation Coordinator | Release or return? | The five findings only |

## Held-out result

Prompts were tuned on 30 development payments. The code was then fixed and run once on 80 new payments with live Laya and reviewers on 26 December 2026.

| Version | Risky stopped (40) | Ordinary returned (40) | Correct (80) |
| --- | ---: | ---: | ---: |
| Original rules, no new evidence | 10 | 26 | 24 |
| Rules with evidence points | 24 | 7 | 57 |
| New panel, warnings always return | 33 | 28 | 45 |
| New panel, allowed to clear warnings (deployed up to ₹20,000) | 33 | 6 | 67 |
| Return on any device or account concern | 33 | 8 | 65 |

- The panel beat the points rule that was fixed beforehand (11 better, 1 worse, exact paired test p = 0.006).
- The last row was added after seeing the results. This one-line rule does almost as well as the panel, so most of the gain comes from the evidence. The panel's advantage over it is two ordinary payments.
- The seven risky payments the panel missed had a recognised device, an established account and no reports. Nothing recorded could reveal them.
- Always returning a warned payment costs 22 ordinary payments here and stops no extra risky ones.

## Repeat with the current code

One reviewer's instructions and the ₹20,000 limit changed after that run. The current code was fixed and run once on another 80 new payments.

| Version | Risky stopped (40) | Ordinary returned (40) | Correct (80) |
| --- | ---: | ---: | ---: |
| Original rules, no new evidence | 11 | 29 | 22 |
| Rules with evidence points | 21 | 6 | 55 |
| Current panel, as deployed | 31 | 5 | 66 |
| Return on any device or account concern | 33 | 6 | 67 |

The panel again beat the points rule (12 better, 1 worse, p = 0.003). Across both runs it was correct on 133 of 160 payments, and the one-line rule on 132. **The six reviewers have not been shown to beat that rule.** Their benefit is a readable explanation. No warned payment in this batch exceeded ₹20,000, so the limit itself was not exercised here. Automated tests and separate live checks cover it.

## What the app does with this now

Since 28 December 2026 fixed rules decide every payment, and the reviewers give a second opinion only when bank staff ask. [Policy and reasons](DECISION-POLICY.md)

| On the 160 unseen payments | Risky stopped | Ordinary returned | Correct |
| --- | ---: | ---: | ---: |
| Reviewers decide when there is a concern | 64 of 80 | 11 of 80 | 133 |
| Rules return every concern | 66 of 80 | 14 of 80 | 132 |
| Rules that let ₹200 or less through to new accounts | 65 of 80 | 14 of 80 | 131 |
| **Current rules**, which ignore account age | 48 of 80 | 11 of 80 | 117 |

The current rules score lower here because these payments assume that 50% to 75% of scams go to new accounts in four of the five scam types. Independent data did not support that, so the rule was removed. [Evidence](MULE-DATA.md)

## One reviewer against six

An [ACL 2024 paper](https://aclanthology.org/2024.acl-long.331) reports that one model with strong prompts nearly matches multi-agent discussion. This was tested on the 80 unseen payments with a phone or account concern, using the coordinator's model, all the facts and four worked examples.

| Version | Risky returned | Ordinary released | Correct |
| --- | ---: | ---: | ---: |
| Six reviewers | 64 of 66 | 3 of 14 | 67 of 80 |
| One reviewer | 47 of 66 | 5 of 14 | 52 of 80 |
| Always return, no AI | 66 of 66 | 0 of 14 | 66 of 80 |

- **Six separate roles did better than one reviewer** (exact paired p = 0.01). The single reviewer often accepted a new phone because the recipient was familiar, which is how an account takeover looks.
- **The panel barely beats having no AI.** Its value is the explanation and the few ordinary payments it releases.
- Only one prompt was tried, and its fourth example may have encouraged that mistake. It was not adjusted afterwards, because that would tune it to these payments.

Repeat it with `python tests/compare_single_reviewer.py run`. It needs the hosted model keys and the saved results of experiment 2.

## Listener and explainer

On 27 December 2026 two agents with new jobs were built and tested. Pass marks were written into the test files before any run. Neither passed, so neither is in the app.

**The listener** read the payer's own words and matched them to known scams. It was compared with two choices that need no AI, on 90 unseen stories: 45 scams and 45 genuine payments, in English, Hindi and Telugu. Gemini wrote the stories from fixed descriptions and played an honest payer. The listener was a Nemotron model.

| Version | Scams caught | Genuine flagged | Right |
| --- | ---: | ---: | ---: |
| Today's question: is anyone telling you to pay? | 41 of 45 | 5 of 45 | 81 of 90 |
| Buttons: what is this payment for? | 37 of 45 | 4 of 45 | 78 of 90 |
| Listener | 42 of 45 | 2 of 45 | 85 of 90 |

It had to beat both with an exact paired p below 0.05. It reached 0.39 against today's question and 0.065 against the buttons. It may be a little better, but this test cannot show it, and it would send private words to an outside service.

**The explainer** wrote about 80 unseen payments with a concern. Gemini judged every second one, in both orders and without names.

| Text | Left out a danger sign | Judge's choice |
| --- | ---: | --- |
| AI text for the payer | 64 of 80 | Lost to the fixed sentences, 0 to 32 |
| Fixed sentences for the payer, already in the app | 0 of 80 | |
| AI note for the bank | 0 of 80 | Beat the coordinator 37 to 2. No clear difference from the fixed note, 9 to 13 |
| Fixed note for the bank, new | 0 of 80 | **Beat the coordinator 38 to 0** |

- Seven AI payer texts advised sending a smaller amount next time, which is dangerous advice.
- All 80 coordinator summaries used internal words such as "danger area".
- **The fixed bank note is now shown at the top of each case.** It lists danger signs first and needs no AI. It was corrected after this test: it had left out bursts of payers and rapid payments, and called small amounts large. The corrected wording has not been judged again.

**Limits.** The stories and payments are invented, and the simulated payer answers honestly. A frightened or coached person may not. The judge is also an AI. An earlier attempt with a different story writer stopped at the service's request limit before any result was saved or seen.

Repeat with `python tests/compare_listener.py run --split test` and `python tests/compare_explainer.py run`. They need the hosted keys, and the second also needs the saved results of experiment 2.

## Were the new roles different?

Average pairwise agreement fell from 84% to 66%, and unanimous panels from 60% to 16%. The recipient and device reviewers were the most useful: an objection from either one stopped 32 risky and 6 ordinary payments. The behaviour analyst objected to 29 of 37 ordinary payments, because the amounts in these scenarios are unusual by design. The advocates mainly provide a readable explanation.

## Limits of experiment 2

- **The evidence is invented.** Its probabilities, listed in `tests/compare_evidence.py`, make risky payments more likely to have a new device, a new account or reports. They largely determine the result. Real signals are weaker and attackers adapt.
- The sample is small. With 40 payments per group, 33 stopped has a 95% interval of 68% to 91%.
- The scenario families are the same as in experiment 1, with new random values.

## Reproduce experiment 2

`run` needs the private Laya service and hosted models. `report` works offline from the saved files.

```powershell
python tests/compare_evidence.py report --split test
python tests/compare_evidence.py report --split rerun
```
