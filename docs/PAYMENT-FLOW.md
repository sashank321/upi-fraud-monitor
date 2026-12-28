# How the simulator handles payment risk

The first question for a sender is whether the receiver has already been credited. A pending reservation can be stopped. A completed credit stays posted. A report is local to this simulator and does not contact a bank or payment network.

## What each path does

| Situation | What the sender experiences | What the app does |
| --- | --- | --- |
| ₹40 at the canteen | It is paid at once. | Checks balance, limits, reports and recent activity. |
| ₹450 for lunch | It is paid within a few seconds. | Rules find nothing unusual. Laya's opinion is recorded. |
| ₹45,000 college fee | The app explains why it is unusual and asks if someone is telling them to pay. It then waits, and can be cancelled. | Requires the answer before reserving money. Credits after the waiting period unless cancelled or reported. |
| Payment from a new phone | The app asks for the password. | Allows up to ₹5,000 in 24 hours. |
| Reported recipient account | The app shows the reports before paying. A payment that is still sent comes back at once, with the reason. | Fixed rules return it. The payer's answer cannot clear a report. |
| First payment to a very new account | The app says how new it is. Up to ₹200 goes through. More than that comes back. | Fixed rules decide, so a new shop can still take small payments. |
| Someone asks for ₹450 to unlock a refund | They choose **Report without paying**, or answer "Yes, or I am not sure" and are told to stop. | Records the report, returns pending payments and blocks the recipient for ten minutes. |
| AI services are down | Nothing changes. | Rules decide. Second opinions are not available until the service returns. |
| Money already went to a scammer | **Something wrong?** shows what to do and the details to give. | Nothing can be recalled. The guidance points to 1930, the bank and cybercrime.gov.in. |

## Decision and ledger boundaries

1. **API and admission.** The sender session owns both payment and reporting requests. Payment keys and report keys have separate scopes. Replaying an identical report returns its original count and expiry. Reusing that key for a different report fails.
2. **Safety reports.** The new `POST /api/sender/safety-reports` endpoint takes a payee, a list of safety signals and an `Idempotency-Key`. It writes no new transfer. Older clients can still attach signals to a transfer. Such admitted transfers return the reservation immediately. Receiver views omit report details.
3. **Queue.** SQLite stores jobs and lease tokens. Workers take the next available job immediately after completing one, then wait when idle. A report closes matching jobs and invalidates their leases. Responses already in flight may still incur provider cost, but a late response cannot change a closed payment.
4. **Second opinion.** Bank staff can ask six AI reviewers about a case. Three specialists work in parallel, each with only its own evidence. Two advocates then argue opposite cases, and the coordinator sums up. Their answers are stored through code that cannot settle, return or change a payment.
5. **Credit.** A SQLite write transaction orders cancellation, reports and posting. Whichever commits first determines whether a reservation can still be stopped. Receiver verification checks paired journal entries. Customer polling skips the bank journal and investigation steps.

## Local replay

Run `python tests/replay_payments.py` from the project root. Each scenario uses a fresh temporary ledger and scripted model answers.

| Scenario | Laya calls | AI reviewer calls | Outcome |
| --- | ---: | ---: | --- |
| ₹40 tea | 0 | 0 | Credited |
| ₹450 lunch | 1 | 0 | Credited |
| ₹450 refund request, reported by the sender | 0 | 0 | Returned |
| ₹45,000, confirmed by the sender | 1 | 0 | Credited after the waiting period |
| ₹700 to a reported account | 1 | 0 | Returned |
| ₹450 while the reviewers are offline | 1 | 0 | Credited |

With Playwright available to Node and Chrome installed, run `npm run build` and `node tests/browser_smoke.cjs`. Set `PYTHON` to your Python executable if needed. The browser test uses a temporary database and a loopback server. It leaves screening jobs pending to exercise reporting before credit. It checks phone and desktop layouts, reload persistence, receipt text, a ₹40 payment, a pending retry, balances and reconciliation.

## Where the experience can still hurt

- **Busy recipients.** In the [earlier synthetic benchmark](PAYMENT-BENCHMARK.md), the system held 45 of 60 legitimate payments to recipients with steady traffic. That is a reason to investigate merchant context. It does not justify lowering a release threshold. Compare candidate policies on independently labelled cases before changing it.
- **Missing evidence.** A convincing scam can look identical to a routine purchase. An unreported small payment can post immediately. Neither rules nor AI reviewers can infer facts missing from the record.
- **Mistaken reports.** A report stops every pending payment to the selected recipient, including legitimate ones. The dialog names the recipient and explains the ten-minute pause. There is no automatic resend when it ends.
- **Fixed rules are blunt.** They return a genuine first payment above ₹200 to a new account, and any payment to an account someone reported by mistake. Monitor missed fraud, genuine returns and time to credit separately.
- **Deployment.** This is a single-payer simulator. Its reservation and cancellation features operate on a local ledger. Real payment intervention would require an authorized integration and independent validation.
