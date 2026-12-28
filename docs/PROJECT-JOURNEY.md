# Project journey

What existed at the start, what changed and why, what went wrong, and where the project goes next. Last updated 27 December 2026.

All money, accounts and evidence in this project are simulated. [What is missing for real use](REAL-WORLD-READINESS.md)

## 1. What was there at the start

The starting point is commit `a5d1a8a` (22 December 2026). It was already a substantial, working simulator:

- Sender, receiver and bank screens in React, with a Python server and a SQLite ledger that always balanced.
- Fraud rules for unusual amounts, bursts and split payments.
- **Laya**, a local AI model that screened payments of ₹250 or more.
- Six AI reviewers for held payments, and OpenBot to replay cases.
- Spending limits, a stop switch, cancellation, scam reports, retries, and an HTTPS pilot setup.
- 76 recorded passing tests, a synthetic benchmark and honest notes on its limits.

An advisory risk score and backup AI providers were added on 23 December, alongside the first review. They were not part of the work described below.

## 2. What the first review found

| Finding | Evidence |
| --- | --- |
| Held payments were never released | All 11 reviewed payments in the demo history were returned, as were 10 more on test copies |
| Reviewers treated harmless facts as danger | One rejected ₹253.21 because the usual amount was ₹256.40 |
| Laya's final decision was close to random | Its median score was 0.68 for ordinary and 0.69 for risky payments, with all reviewers approving |
| Some AI models no longer worked | Several timed out or returned errors on every call |
| The start script failed on this computer | It needed PowerShell 7 and used an old Wi-Fi address |

## 3. What was done, in order, and why

| Step | Why | Result |
| --- | --- | --- |
| Clarified the reviewer prompt and made Laya's final choice advisory | Honest payments could not get through | Ordinary held payments were released on test copies |
| Replaced dead models and fixed the start script | Reviews were slow and the app would not start | No reviewer failed in the repeated test |
| Compared rules, Laya and reviewers | To learn whether the AI earns its place | **It added almost nothing.** The six reviewers mostly repeated the rules |
| Added simulated device, account age and scam report evidence | Reviewers with the same facts reach the same answer | Correct decisions on 80 new payments rose from 24 to 67. A one-line rule using the same evidence scored 65 |
| Gave each reviewer one job and its own evidence | To make their opinions independent | Unanimous panels fell from 60% to 16% |
| Limited what reviewers can clear to ₹20,000 | A check released ₹90,000 despite three warnings | Warned payments above the limit are returned |
| Built protection against swapped shop QR codes | Small, normal-looking payments pass every amount check | A code that belongs to someone else cannot be paid in this app |
| Limited wrong passwords per account | One person could lock everyone out | Only the targeted account is limited |
| Added a GitHub test workflow and a readiness list | To catch regressions and be clear about limits | The workflow starts once the code is pushed |

Full numbers and limits are in the [comparison](PIPELINE-COMPARISON.md) and [QR safety](QR-SAFETY.md) documents.

## 4. Mistakes made along the way

- **Laya was credited too early.** An interim update said it helped with new kinds of fraud. The complete data showed it held every unfamiliar payment, good or bad.
- **A recommendation left out its test range.** "No extra risky payments" was true only up to ₹20,000. The ₹90,000 case was found afterwards.
- **The first QR version was described too generously.** Attacking it showed that one person could frame an innocent account, raise false alarms or, as a shop, block other shops' checks. The alert also closed too easily, and most of the shopkeeper screen was in English.
- **It protected the wrong person first.** Most customers use other UPI apps, so a check inside this app would rarely be seen. The shopkeeper needs protection that works whichever app the customer uses.

## 5. The second pass on shop protection

The mistakes above led to this work, finished on 26 December 2026.

| Item | Result |
| --- | --- |
| QR holes | Closed, with tests that attack each one. Customers cannot accuse an account, and two shops must confirm |
| Payments-stopped warning | On 300 new invented shops, false alarms on fewer than 1% of days. Full swaps were found the same day at shops with 40 or more payments a day |
| Shop card | Fully shown and spoken in English, Hindi and Telugu |
| Printed shop code | Testing found it came out blank, then cut off. It now prints as a full page |
| Reviewer test repeated | 66 of 80 correct. A one-line rule scored 67 |

**Still weak:** the warning does not help shops with about ten payments a day, and it usually misses a swap of only some codes. Those shops depend on the counter check and spoken payments.

**Added on 27 December:** a separate offline [counter check](COUNTER-CHECK.md) that works with real UPI codes, published at <https://sashank321.github.io/counter-check/>. Testing changed it twice. The first version could miss a fake placed beside a genuine code, and a step meant to help in dark rooms made reading worse.

## 6. The full audit

On 27 December every screen was used as a payer, a shopkeeper and a first-time visitor. It found problems the earlier work had missed.

| Found | Changed |
| --- | --- |
| A returned payment gave no reason | Each one now says why and what to do |
| Honest people waited for reviewers who always agreed | Reviewers run only when there is a concern. Accuracy on 160 test payments is unchanged |
| Large honest payments and new phones were refused | They are explained, confirmed, limited or delayed |
| An AI outage stopped ordinary payments | Fixed rules carry on |
| No help for someone already scammed | A page with steps, voice and the details to give |
| The page stayed blank for 15 seconds on a slow connection | About 6 seconds, with a message while loading |
| Shops with ten payments a day were never warned | Found within about a day in simulation |
| Results on screen were out of date | Replaced with the current comparison |
| The payer's screens were only in English | English, Hindi and Telugu |

Testing also caught new mistakes before release. Reporting a scam during the waiting period crashed at first.

## 7. Learning from published studies

Later the same day, eleven papers and reports on UPI, payment fraud and AI agents were checked for ideas that serve small shops. [The full table](UPI-FRAUD-RESEARCH.md) lists each one.

- **Added:** the daily shop sign, helper phones, "Save for later", clearer ways to stop, warnings on new and reported recipients, and spoken practice.
- **Rejected after testing:** a green trusted badge, which would have sat on more risky payments than ordinary ones, and replacing six reviewers with one, which made more mistakes.
- **Not attempted:** mule-account signals, because they need bank records. Some were tested later on [independent synthetic data](MULE-DATA.md).

Testing caught one bug before release. The "new to you" warning first counted payments made by other people.

## 8. Two new agents that did not pass

A listener for the payer's own words and an explainer were built and tested against choices that need no AI. The listener was slightly ahead but not clearly better. The explainer often left out the danger. [Results](PIPELINE-COMPARISON.md#listener-and-explainer). A fixed bank note, written only as a comparison, beat the coordinator's summary 38 to 0 and is now in the app.

## 9. Rules decide

On 28 December fixed rules took over every decision, and the six agents became an optional second opinion for bank staff. The plain rule had one serious flaw: it would have returned every first payment to a new shopkeeper. Small payments to new accounts now pass. Testing also found that repeating a failed opinion kept a summary written without the missing reviewer, so everything after a missing answer is now asked again.

## 10. Independent data removes a rule

Later that day the warning signs were tested on synthetic data from the Reserve Bank Innovation Hub. The rule against new accounts did no better than chance and hit most honest accounts, so it was removed. One rare sign, an account waking up after months, was added as a question. [Method, results and mistakes](MULE-DATA.md)

## 11. Direction from here

**The focus moves from more AI to protecting the shopkeeper.** Two results support this. Independent evidence helped far more than extra reviewers, and the shopkeeper is protected whichever app customers use.

1. **Next in the code:** translate sign-in and settings, and let several shops and payers use the simulator at once.
2. **Next with people:** show the shopkeeper screen to two or three real vendors. Have native speakers check the Hindi and Telugu. Change the design based on what confuses them.
3. **First real trial:** the counter check with two or three shops. It needs no AI, bank or payment data. The quiet-payment warning can follow, but it needs the shop's payment records, which only its bank or payment provider can supply.
4. **Only with a licensed partner:** real payment data, silent testing beside live payments, a privacy and security review, and legal advice on holding payments.

The AI reviewers stay as a way to explain decisions. They should not decide on real money unless they clearly beat simple rules on confirmed real cases.
