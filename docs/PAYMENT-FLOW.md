# How the simulator handles payment risk

The first question for a sender is whether the receiver has already been credited. A pending reservation can be stopped. A completed credit stays posted. A report is local to this simulator and does not contact a bank or payment network.

## What each path does

| Situation | What the sender experiences | What the app does |
| --- | --- | --- |
| Someone requests ₹450 to unlock a refund | Choose **Report without paying**. No amount or payment confirmation is needed. | Record a recipient-specific report, return pending reservations and start the ten-minute pause in one transaction. |
| ₹40 at the canteen | An ordinary payment posts during submission. | Check balance, pause, spending limits, safety reports, the rolling budget and [recent activity](DECISION-POLICY.md). Only quiet small payments skip inference. |
| ₹450 for lunch | Screening can clear the payment without a panel. | A screening worker calls Laya. A hold reserves funds for review. |
| First large rent payment | A legitimate payment can be held. The sender can cancel before credit. | Two review workers handle holds separately from screening. A release decision starts a 20-second cancellation window. |
| Reviewer unavailable | The receipt explains that a check failed. | Return the reservation after the affected batch. Skip reviewers that could no longer change the outcome. |
| A retry after reversal | Confirmation requests a fresh decision. | Recheck limits, evidence and queue capacity, reserve funds once, link the retry and screen it. A duplicate confirmation returns the same reference. |

## Decision and ledger boundaries

1. **API and admission.** The sender session owns both payment and reporting requests. Payment keys and report keys have separate scopes. Replaying an identical report returns its original count and expiry. Reusing that key for a different report fails.
2. **Safety reports.** The new `POST /api/sender/safety-reports` endpoint takes a payee, a list of safety signals and an `Idempotency-Key`. It writes no new transfer. Older clients can still attach signals to a transfer. Such admitted transfers return the reservation immediately. Receiver views omit report details.
3. **Queue.** SQLite stores jobs and lease tokens. Workers take the next available job immediately after completing one, then wait when idle. A report closes matching jobs and invalidates their leases. Responses already in flight may still incur provider cost, but a late response cannot change a closed payment.
4. **Review.** Three specialists work in parallel, each with only its own evidence. An ordinary case advocate and a fraud case advocate then see all facts and those findings. The coordinator goes last and sees only the findings. The orchestrator returns the payment early if an assessment is unavailable or two specialists object. Release needs all six assessments, the coordinator’s support, fewer than two specialist objections and no sender report. Laya’s final choice is recorded as advice. If Laya cannot answer, the reservation is returned.
5. **Credit.** A SQLite write transaction orders cancellation, reports and posting. Whichever commits first determines whether a reservation can still be stopped. Receiver verification checks paired journal entries. Customer polling skips the bank journal and investigation steps.

## Local before and after replay

Run `python tests/replay_payments.py` from the project root. Each scenario uses a fresh temporary ledger, real payment code and scripted model responses. Counts include the local screening and final decisions plus hosted reviewer attempts. The retry row totals two attempts. Counts measure work scheduled under these fixtures. They cannot establish production latency, cost savings or detection accuracy.

| Scenario | Before, local + hosted | After, local + hosted | Outcome after change |
| --- | --- | --- | --- |
| ₹40 tea | 0 + 0 | 0 + 0 | Credited |
| ₹450 lunch, clear decision | 1 + 0 | 1 + 0 | Credited |
| ₹450 refund request, embedded report | 2 + 6 | 0 + 0 | Returned |
| ₹45,000, reviewers oppose release | 2 + 6 | 1 + 3 | Returned |
| ₹450, every reviewer times out | 2 + 6 | 1 + 4 | Returned |
| ₹45,000 reversal followed by a confirmed retry | 2 + 6 | 2 + 6 | Both attempts returned. Previously the second credited immediately. |

With Playwright available to Node and Chrome installed, run `npm run build` and `node tests/browser_smoke.cjs`. Set `PYTHON` to your Python executable if needed. The browser test uses a temporary database and a loopback server. It leaves screening jobs pending to exercise reporting before credit. It checks phone and desktop layouts, reload persistence, receipt text, a ₹40 payment, a pending retry, balances and reconciliation.

## Where the experience can still hurt

- **Busy recipients.** In the [earlier synthetic benchmark](PAYMENT-BENCHMARK.md), the system held 45 of 60 legitimate payments to recipients with steady traffic. That is a reason to investigate merchant context. It does not justify lowering a release threshold. Compare candidate policies on independently labelled cases before changing it.
- **Missing evidence.** A convincing scam can look identical to a routine purchase. An unreported small payment can post immediately. Even six agents cannot infer facts missing from the record.
- **Mistaken reports.** A report stops every pending payment to the selected recipient, including legitimate ones. The dialog names the recipient and explains the ten-minute pause. There is no automatic resend when it ends.
- **Provider failure.** Returning a legitimate payment can disrupt checkout. The interface distinguishes an unavailable check from a safety stop. Monitor false holds, missed fraud, returns due to outages, reviewer calls, and time to credit or return separately.
- **Deployment.** This is a single-payer simulator. Its reservation and cancellation features operate on a local ledger. Real payment intervention would require an authorized integration and independent validation.
