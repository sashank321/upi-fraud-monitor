# Payment benchmark

These results predate the current [payment flow](PAYMENT-FLOW.md). Earlier runs treated sender reports as review cases. A fresh run counts immediate safety stops separately from unavailable screening.

The benchmark submits 126 synthetic payments to the actual pilot HTTPS endpoints. It uses a fresh ledger, the pinned Laya checkpoint, the configured hosted reviewers, signed-in sender and receiver accounts, and actual ledger postings. It uses one simulated payer and three receivers on one host.

## Workload

- Ten waves contain ordinary cafeteria purchases, two established rent instalments, eight payments with observable warning signs, four unreported social-engineering payments, and two legitimate but unusual payments.
- The final wave sends twelve ordinary payments concurrently into an eight-slot queue. The client retries backpressure responses with the original idempotency key. It also checks four simultaneous replays, a changed payload with the same key, and receipt access as the wrong receiver.
- Only the isolated app's business clock advances, by sixteen virtual minutes after each wave resolves. This simulates gaps in one payer's history. Model, API and network work runs in real time, and no payment's measured interval crosses a clock jump.
- The runner verifies every receiver receipt and journal, matches each receiver's credits against final outcomes, and checks that funds and every reference reconcile at the end.

The four unreported scams deliberately share the visible characteristics of normal purchases. Their synthetic labels are known to the evaluator only. Results describe this mix and test host. A bank partner would need independently adjudicated payment and dispute data to estimate fraud recall, false holds, and latency at real payment volumes.

The November 27 runs used Docker Desktop with 16 visible CPUs and about 15.3 GiB of memory. Laya used four CPU threads. Hosted reviewer network and provider time is included in payment timing.

## Measured results

| Metric | Original | Updated |
| --- | ---: | ---: |
| Accepted payments | 126 | 126 |
| Legitimate payments held | 14 of 114 | 6 of 114 |
| Legitimate payments returned | 10 of 114 | 6 of 114 |
| Ordinary cafeteria payments held around the two rent instalments | 9 | 1 |
| Observable-risk cases held and returned | 8 of 8 | 8 of 8 |
| Unreported scams that settled | 2 of 4 | 4 of 4 |
| Legitimate payment resolution, p95 | 29.78 s | 19.03 s |
| Screen-clear payment resolution, p95 | 5.59 s | 5.33 s |
| Observable-risk payment resolution, median | 18.82 s | 15.26 s |
| Observable-risk payment resolution, p95 | 27.86 s | 29.81 s |
| All held payments, p95 | 41.03 s | 29.81 s |
| Incomplete hosted reviews | 0 of 24 holds | 2 of 14 holds |
| Burst submissions that first received HTTP 503 | 4 of 12 | 4 of 12 |

All 252 accepted payments resolved and reconciled. Both runs ended with zero stranded reserves, zero mismatched postings and matching receiver credits. The four overloaded submissions in each run succeeded after retry. The four concurrent replays returned one existing reference. A conflicting payload received HTTP 409, and a different receiver's receipt lookup returned HTTP 404.

The two older holds on unreported scams came from observable transaction patterns in those windows. The updated run cleared four cases with no direct evidence of coercion. Reducing false holds also removed incidental protection from over-sensitive rules. The two incomplete hosted panels returned both reservations. One of those cases was a legitimate payment. Logs recorded provider timeouts and missing structured response fields.

In the updated run the median admission response was 66 ms. The 12-payment burst took up to 8.09 s from admission to final outcome, and one submission took 5.23 s just to get admitted after backpressure. The slower path is the investigation and queue drain. The comparison uses one workload per version, and hosted latency varied between runs.

The final image also passed 51 regression tests and 24 Laya screening fixtures. In an additional outage drill the stopped Laya service caused readiness to report HTTP 503. A direct payment submission was admitted and its reservation returned in 4.18 s. The receiver had no credit, the ledger reconciled, and readiness recovered after Laya restarted. A production ingress can use health and queue signals before forwarding new payment attempts.

## Run it again

Build the UI with `npm ci` and `npm run build`. Configure the HTTPS settings listed in [the pilot runbook](PILOT-DEPLOYMENT.md), a dedicated test clock directory, and a local TLS certificate with both the `localhost` DNS name and the `127.0.0.1` IP address. Use a fresh Compose project name and loopback port for each run. The clock override is only for benchmarks.

```powershell
$env:UPI_PILOT_URL='https://localhost:18444'
$env:UPI_PILOT_PORT='18444'
$env:UPI_BENCHMARK_CLOCK_DIR='./data/payment-benchmark/run'
New-Item -ItemType Directory -Force -Path $env:UPI_BENCHMARK_CLOCK_DIR
Set-Content -NoNewline "$env:UPI_BENCHMARK_CLOCK_DIR/clock.txt" '0'
docker compose -p upi-benchmark-run --env-file data/pilot.env -f compose.pilot.yml -f tests/benchmark.compose.yml up --build -d --wait
python tests/benchmark_payments.py --port 18444 --cert data/pilot-tls.crt --signins data/pilot.signins.json --clock data/payment-benchmark/run/clock.txt --output data/payment-benchmark/run/results.json
docker compose -p upi-benchmark-run --env-file data/pilot.env -f compose.pilot.yml -f tests/benchmark.compose.yml stop
```

## Changes exercised

The coordinator frames the case and three independent specialists investigate in parallel. The case brief reads all three findings before the policy reviewer and Laya decide. All six reviewers still have to return valid assessments, and release still needs at least four affirmative votes. Sender cancellation fences off late review results.

Screening reads up to 512 recent qualifying payments for the sender and a separate 512-payment sample for the recipient. This preserves a history for infrequent recipients when frequent purchases fill the sender's sample. In a separate local SQLite probe with 100,000 historical rows, median evidence collection fell from about 215 ms to 18 ms. That probe includes the existing inbound-activity query and does not measure model latency.

The distributed spending check removes the largest debit from its volume calculation when that debit accounts for more than 60% of the window's total. Independent checks evaluate unusual individual amounts, same-recipient concentration, and the absolute payment count. The change addresses routine cafeteria purchases that were held after a single rent instalment dominated the total.

## Fresh easy and medium screening benchmark

`tests/benchmark_holdout.py` pre-generates 540 synthetic target payments with a fixed seed, unique amounts, and nine labelled scenario families. Each target starts with independently generated recipient history, normal activity, or a relevant risk pattern. The runner creates a fresh temporary ledger per case to avoid letting one trial’s holds or credits change another trial’s history. It supplies recent fixture events as historical context and never supplies the benchmark’s ground-truth labels to Laya or the hosted reviewers.

Every target goes through payment admission, the real pinned Laya checkpoint, policy checks and ledger reconciliation. The benchmark checks that each initially held payment has a pending receiver receipt. It then returns those reservations for cleanup. The runner separately replays up to two observed holds per cohort using the real hosted panel and final decision. Cleanup reversals are excluded from the panel results. Screening timings include local admission and inference from the benchmark process. Network-facing HTTP throughput and fraud recall on bank traffic require separate evaluation.

The risk mix is deliberately enriched to compare easy and medium cases. Explicitly reported deceptive requests form the easy-risk cohort. Medium-risk cohorts cover concentrated incoming activity, rapid spending across recipients and repeated lower-value payments to the same recipient. Labels describe the synthetic scenario, and normal and risky activity overlap in amount. Fraud that leaves no evidence in the visible inputs remains outside this workload.

Run the benchmark inside an isolated application container on the model network with `PYTHONPATH=/app`. Place the benchmark file and its companion `benchmark_payments.py` in the same directory. Set an output path on the isolated writable volume. The runner saves per-case results and the exact generated fixtures.

### November 28 results

| Scenario | Difficulty | Label | Held |
| --- | --- | --- | ---: |
| Familiar purchase | Easy | Legitimate | 3 / 60 |
| Recurring bill | Easy | Legitimate | 2 / 60 |
| Reported deception | Easy | Risky | 60 / 60 |
| Quiet first payment | Medium | Legitimate | 11 / 60 |
| Steady recipient traffic | Medium | Legitimate | 45 / 60 |
| Legitimate busy session | Medium | Legitimate | 0 / 60 |
| Concentrated new-recipient traffic | Medium | Risky | 58 / 60 |
| Risky burst across recipients | Medium | Risky | 54 / 60 |
| Risky split payments | Medium | Risky | 47 / 60 |

The monitor held 219 of 240 labelled-risk payments (91.3%) and 61 of 300 legitimate payments (20.3%). All 21 missed risky cases received a simulated credit. Medium-risk recall was 159 of 180 (88.3%). Risky target amounts ranged from ₹49.71 to ₹971.01. Screening took 0.80 seconds at p50 and 0.96 seconds at p95. All 540 ledgers reconciled, each receiver receipt matched its posting, and no reservation remained after benchmark cleanup.

Steady recipient traffic produced 45 of the 61 false holds. In 37 of those 45 cases, Laya chose to clear with confidence below the active threshold. This cohort represents legitimate first-time payments to recipients with ordinary traffic spread through the day. Repeated lower-value payments to one recipient accounted for 13 of the 21 missed risks. The fixed 70% shadow rule held the same 219 risky cases and increased legitimate holds to 142 of 300 (47.3%). These results support investigating how the model represents normal recipient traffic and how it aggregates repeated moderate payments before adjusting thresholds.

Laya’s raw choice held 140 of 240 risky and 21 of 300 legitimate cases. The higher recall of the complete screening pipeline depends on its contextual safeguards and confidence policy.

In the 16 separate hosted replays, every panel returned six valid assessments. The pipeline returned funds in all eight risky replays and all eight legitimate replays. Resolution took 10.63 seconds at p50 and 15.71 seconds at p95 in this selected sample. The legitimate reversals show that downstream reviewers did not recover the sampled false holds. The sample was selected from payments already held and omits cleared payments.

The host suspended during screening. The runner recovered 510 completed cases and generated 30 fresh, cohort-matched replacements with seed `281127`, preserving 60 cases per scenario. The app’s policy and the model checkpoint stayed fixed throughout the test.

### November 29 backend follow-up

The 540-payment figures above describe the screening policy before the ₹250 admission rule. A paired follow-up replayed 12 cases per cohort through the revised backend. Legitimate holds fell from 13 of 60 to 4 of 60. Risky payments kept from credit fell from 43 of 48 to 36 of 48. Eight low-value cases labelled risky from concentrated recipient traffic credited under the new rule. Stronger split-payment checks caught one additional case in the group at or above ₹250. All four low-value cases with an explicit scam report were returned at admission. These are paired simulator results, recorded before any hosted review of the model holds.

The new route posted ₹10 and ₹249.99 in an isolated Laya outage. A ₹250 transaction still entered the model workflow and had its reservation returned during the outage. Existing controls and the short-window aggregate limit continue to apply to low-value payments. The admission route leaves no model score in the shadow comparison.

## What a bank pilot still needs

Start with shadow scoring of bank-authorized events and measure latency, false holds, and missed fraud against independently adjudicated outcomes. Verify beneficiaries through the partner's directory and use its authentication and authorization path. Route risk-based step-up or holds only at an agreed point before the bank submits the payment. Use bank event IDs, reconciliation and dispute workflows to handle an uncertain status or a completed debit. The simulator returns a reservation from its own ledger. [NPCI beneficiary name circular](https://www.npci.org.in/uploads/UPI_OC_No_101_A_FY_2025_26_Strengthening_beneficiary_name_verification_and_display_during_UPI_transactions_eb7bd7ed72.pdf) · [RBI authentication directions](https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12898) · [RBI failed-transaction framework](https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11693)

Add verified device and session changes, recipient intelligence, and customer-reported coercion where the partner has a lawful source. Test multiple payers, provider outages and quotas, failover of the ledger and queue, privacy controls, and reconciliation against the upstream bank. Set a hard real-time deadline with the partner for any decision that blocks payment.
