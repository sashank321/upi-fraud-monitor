# Activity checks around Laya

The simulator uses the pinned Laya checkpoint with a versioned decision policy, `activity-v2`. Its weights and screening thresholds are unchanged. A material warning can require investigation even if Laya chooses to clear. A warning cannot establish fraud or authorize release.

## Screening changes

- A transfer below ₹250 now uses the same activity checks as a larger one. If any warning applies, the reservation enters screening. At capacity, the app returns a busy response without taking funds. The sender safety stop and small-payment budget still apply.
- For a first payment, the recipient triggers a warning when at least four distinct senders paid within 30 minutes and they represent at least 40% of the day's distinct senders over a rolling 24 hours. Previously the rule required five senders and 50%.
- For a burst, count the current payment and destination once. Five or more payments to at least three destinations within ten minutes trigger a warning when spending reaches both ₹2,000 and six times the sender median. This rule requires three historical payments. The existing adjustment removes a single dominant payment from the volume comparison.
- For repeated payments to an established recipient, an additional check covers three or more payments within ten minutes that all exceed the recipient median, average at least 1.5 times that median and sum to at least ₹1,500. The existing amount and frequency checks remain active.

All cutoffs are simulator heuristics. Earlier settled history and recent activity stay separate. The ten-minute activity window counts held payments by creation time and settled payments by settlement time. A delayed release therefore stays visible for ten minutes from credit. At exactly ten minutes a normal settled payment moves into earlier history and leaves recent activity. The separate small-payment budget still uses submission time.

## Why a merchant rush needs context

A simulated ₹125 first purchase at a lunch counter with five of ten distinct payers arriving in half an hour triggered a hold. A legitimate shop and a suspicious recipient can show this same pattern. For flagged recipients, the app now fetches distinct payer counts for the corresponding 30 minutes on each of the prior seven days. The bank view, reviewers and final Laya decision receive those counts. Zero means no recorded activity. A repeat rush never clears a payment automatically. A sender report still stops a pending payment.

## Paired local evaluation

Each row below compares the prior application policy with the revised policy at the end of screening. The simulator used fresh in-memory SQLite ledgers for each case. It checked that the journal balanced and receiver status matched the outcome. The evaluation ended before hosted review, so a hold may later be released.

| 540 synthetic transactions per run | Before | After |
| --- | ---: | ---: |
| Risk-labelled payments credited, out of 240 | 67 | 4 |
| Risk-labelled payments held for review | 113 | 176 |
| Risk-labelled payments stopped by sender reports | 60 | 60 |
| Ordinary payments held, out of 300 | 18 | 18 |
| Ordinary payments credited | 282 | 282 |

The first comparison reuses archived Laya clear probabilities for the same cases. The baseline includes the previous ₹250 shortcut and immediate safety returns, so it differs from the original all-model benchmark. The 63 additional holds came from 54 recipient bursts, five repeated-payment clusters and four bursts across recipients. Total holds rose from 131 to 194. Size review capacity for the extra load before a pilot.

A second run used a fresh seed with the same scenario generator and forced a 99% clear recommendation on every model call. Risk-labelled credits fell from 66 to 6. Neither version held any of the 300 ordinary examples in this stress test. It isolates rule behavior under an overconfident model.

These scenarios informed policy development. Their labels are synthetic and separate traffic patterns more cleanly than real merchants may. The checkpoint was offline. New evidence can change live model responses, latency, reviewer workload and final outcomes. Validate with a time-separated dataset that includes genuine merchant rushes and independently confirmed fraud before deciding on deployment.

## Releasing a held payment

A held payment is released only with all six assessments, the coordinator’s support, fewer than two specialist objections and no sender report. The sender then has the usual cancellation window. A recorded warning sends a payment to review. The panel may clear it up to ₹20,000, the largest amount it was tested on. Above that, a warned payment is returned. In a check without this limit, the panel released ₹90,000 to a new recipient despite three warnings, because the device and account looked clean. A person tricked into paying from their own phone produces the same evidence.

A device the sender has not used, a scam report on the recipient account, or a first payment to an account under 30 days old also sends a payment to review, including small ones. These concerns do not decide the outcome by themselves.

Laya still gives a final choice, which is stored and shown as advice. It previously needed 70% confidence to release. In a check on 23 December 2026 with 36 held synthetic payments, that confidence barely responded to the reviewers and did not separate ordinary from risky payments. With six simulated approvals the median settle probability was 0.68 for ordinary payments and 0.69 for risky ones, and the old rule would have released 6 of 18 ordinary and 9 of 18 risky payments. If Laya cannot answer, the reservation is still returned.

In the archived synthetic cases, all 176 risky holds had a recorded warning and none of the 18 ordinary holds did. Real fraud will not separate this cleanly. The outcome of a held payment now depends on the reviewers.

## Reproduction

Run from the project root. The first command requires the saved local benchmark. The second generates cases without the archive. The paired files contain the prior application's outcomes and are kept in the local ignored data directory. Omit `--paired` to run only the current policy. Use `--save` with a new filename before making a future policy change.

```powershell
python tests/replay_decisions.py --archive data/holdout-540-results.json --paired data/decision-baseline-frozen.json
python tests/replay_decisions.py --paired data/decision-baseline-stress.json
python -m unittest discover -s tests -q
```
