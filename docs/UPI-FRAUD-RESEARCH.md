# UPI payment and fraud research

Reviewed 24 November 2026. Reddit reports supply examples of what people saw and believed during a payment. They are self-reports with selection bias. NPCI and RBI sources support the payment mechanics and safety guidance. The test cases recreate the relevant conditions with synthetic accounts and amounts.

## What published studies changed in this project

Reviewed 27 December 2026. Each idea had to serve the project's goal, which is protecting small shopkeepers and the people who pay them. It also had to pass a test here.

| Study | What it found | What this project did |
| --- | --- | --- |
| Adewusi and others, [Confirming Payments in Rwandan Mobile Money Systems](https://www.usenix.org/conference/usenixsecurity26/presentation/adewusi), USENIX Security 2026, Distinguished Paper. 30 interviews | 17 of 30 checked the customer's phone at least sometimes. 24 supported a changing secret on the customer's screen. 26 liked alerts on employees' phones. Few accepted touching the customer's phone | **Built** a daily shop sign and helper phones |
| Jain, Varanasi and Dell, ["Who is protecting us? No one!"](https://dl.acm.org/doi/10.1145/3460112.3471961), ACM COMPASS 2021. 24 low-income Indian merchants and 10 agents | 12 were shown fake payment screens. Three had a scammer's code pasted over theirs. One noticed when his payment messages stopped, and a relative helped him find the cause | **Confirms** the main problem, the payments-stopped warning and the need for a trusted helper |
| Akesson, Gathergood and Quispe-Torreblanca, [Preventing Payments Fraud in the FinTech Era](https://www.nottingham.ac.uk/cedex/documents/papers/cedex-discussion-paper-2023-08.pdf), CeDEx working paper 2023. 8,958 UK adults completed all tasks | Clear cancel and postpone buttons on risky payments cut fraud from 22% to 4%. Genuine payments fell from 57% to 50%. Warning text alone was weak and faded | **Built** "Save for later", made the ways out most visible and added advice to call the bank |
| Bird and Mazer, [Uganda trial brief](https://gasa.org/hubfs/Uganda_IVR_Fraud_Policy_Brief.pdf), 2026. 27,162 mobile money users | Audio practice led to 20% lower losses after six to nine months. Reminders without practice did nothing | **Built** six spoken practice stories |
| Kubilay and others, [Can you spot a scam?](https://repository.essex.ac.uk/35913/), Journal of Development Economics 2023. 1,000 respondents in Kenya | Common tips made people suspicious of genuine messages too | **Half the practice stories are genuine** |
| ["To Pay or Not to Pay?"](https://doi.org/10.1145/3779208.3785285), ACM ASIA CCS 2026. 46 UPI users in India | Correct decisions rose from 65% to 83% with nudges. Users rated trust badges highest, then screen-blocking messages | **Built warnings, rejected the green badge.** See below |
| Wang and others, [Are Multi-Agent Discussions the Key?](https://aclanthology.org/2024.acl-long.331), ACL 2024 | One model with strong prompts nearly matched the best multi-agent method on reasoning tasks | **Tested here, not adopted.** One reviewer did worse. [Result](PIPELINE-COMPARISON.md#one-reviewer-against-six) |
| Vance and others, [Tuning Out Security Warnings](https://aisel.aisnet.org/misq/vol42/iss2/3), MIS Quarterly 2018 | People stop noticing a repeated warning. Changing its look slows this | **Not copied.** A changing screen could confuse people who cannot read. The app asks only about unusual payments |
| Ahmad and Deodhar, [mule detection on RBI Innovation Hub data](https://arxiv.org/abs/2610.21314), and Zhang and others, [OCBC mule detection](https://arxiv.org/abs/2607.17586), 2026 preprint and workshop paper | Account age and the balance between money in and out help find mule accounts | **Tested later** on the first paper's dataset, which is synthetic. It removed one of our rules. [Result](MULE-DATA.md) |

### What was measured here

**The daily sign covers the project's weakest spot.** The payments-stopped warning finds a swap that takes half the payments at about 6 of 60 shops with 20 payments a day. In a simulation, an owner who glances at 1 in 10 customers' screens would notice 94% of these swaps within three days.

| Payments a day | Half lost, glancing at 1 in 20 | 1 in 10 | 1 in 4 |
| ---: | ---: | ---: | ---: |
| 5 | 28% | 52% | 84% |
| 10 | 47% | 80% | 98% |
| 20 | 77% | 94% | 100% |
| 40 | 92% | 100% | 100% |

This assumes the owner compares the sign correctly and every payment app shows it. No payment app does today.

**A green badge would mislead.** Of 160 unseen test payments, 30 went to someone the payer had paid before with no reports. Sixteen of those were risky, because a thief using a stolen account often pays a familiar recipient. The app shows only warnings.

These are invented payments. Run `python tests/evaluate_research.py` to repeat both.

### Limits of the sign and helper phones

- Someone who paid today can show that screen again today. The sign stops yesterday's screenshots and payments to other accounts. The owner's own phone comes first.
- A fake app could copy today's sign after one real payment.
- The Rwandan study asked for opinions about mock-ups. It did not measure fraud.
- A helper sees each payment's amount and time. The owner should add only people they trust.

### How far each source was read

The main text of the UPI nudge and UK papers and the whole Uganda brief were read. The Rwandan, Indian merchant and earlier [USENIX Security 2025](https://www.usenix.org/conference/usenixsecurity25/presentation/mungara) papers were read in their main findings and recommendations. The Kenya, ACL and MIS Quarterly papers were read only as abstracts or summaries. The two mule papers were read through extracts. The Uganda brief and UK working paper are not confirmed as peer reviewed.

## Research and published app guidance

- Deepthi Mungara, Harshini Sri Ramulu and Yasemin Acar interviewed 26 UPI users and analysed 16 sources of security advice. Their findings about comprehension and gaps in guidance informed the simulator’s explicit payment confirmation, receipt verification and sender safety prompts. [USENIX Security 2025 paper](https://www.usenix.org/conference/usenixsecurity25/presentation/mungara)
- RBI’s April 2026 discussion paper considers how to reduce authorised push-payment fraud through measures including selected delayed credits and customer-controlled safeguards. Those proposals informed the demo’s pre-credit reservation and sender controls. [RBI discussion paper](https://rbi.org.in/Scripts/PublicationsView.aspx?id=23810)
- Public app guidance documents selected protections. Google Pay describes temporary blocks for suspicious device activity, PhonePe says it assigns transaction risk scores, and Paytm explains how to avoid common credential and payment-request scams. These statements give a basis for comparing visible protections. [Google Pay](https://support.google.com/pay/india/answer/17165523?hl=en-IN) · [PhonePe](https://www.phonepe.com/trust-and-safety/) · [Paytm](https://paytm.com/support/money-transfers/paytm-safe-secure-money-transfer-tips)

## What happens during a UPI payment

1. **Resolve the destination.** A payer chooses a UPI ID or starts from a QR code or an app's payment prompt. For the P2P and P2PM flows covered by NPCI's beneficiary-name circular, the pre-transaction screen displays the ultimate beneficiary name fetched via the Validate Address API. The app should show which account the payment will reach before authorization. [NPCI beneficiary-name circular](https://www.npci.org.in/uploads/UPI_OC_No_101_A_FY_2025_26_Strengthening_beneficiary_name_verification_and_display_during_UPI_transactions_eb7bd7ed72.pdf)
2. **Authorize and route the debit.** The payer confirms the transaction in their payment app using the applicable authorization method. The app and its payment service provider communicate through UPI with the remitter and beneficiary institutions. The remitter debits the payer and the beneficiary institution posts the receiver's credit. Merchant integrations can use QR or app intent, among other supported flows. Checking a person's authorization answers who approved the payment. An authorized payer can still be misled about its purpose. [NPCI UPI overview](https://www.npci.org.in/product/upi) · [NPCI settlement process](https://www.npci.org.in/uploads/UPI_Settlement_Process_256f73e1df.pdf) · [Google Pay India on partner banks](https://support.google.com/pay/india/answer/15277081?hl=en-IN)
3. **Verify status, then reconcile.** A successful payment includes the receiver credit. A timeout can leave the app showing an incomplete or pending result while the PSP or bank determines the outcome. A payer should check the original transaction before submitting a second one. RBI's failed-transaction framework treats a beneficiary credit failure and a missing merchant confirmation as different cases. A confirmed credit, a refund, a failed-payment reversal and interbank settlement are distinct financial events. [NPCI UPI Help](https://www.npci.org.in/uploads/UPI_Help_Brand_Guidelines_86c8c28922.pdf) · [NPCI settlement process](https://www.npci.org.in/uploads/UPI_Settlement_Process_256f73e1df.pdf) · [RBI failed-transaction framework](https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11693)

The monitor reserves simulated funds before posting the receiver credit. Its reversal returns that reservation. A real post-credit dispute or a temporary bank debit hold requires partner-side flows and audit records. RBI's September 2026 KYC consultation includes a draft procedure for customer notices and coordination with law enforcement when a bank suspects money-mule activity. [RBI draft KYC amendment and temporary debit hold procedure](https://www.rbi.org.in/scripts/bs_viewcontent.aspx?Id=5170)

## Patterns and product decisions

| Pattern | Evidence and response |
| --- | --- |
| **“Pay to receive” or “approve to get a refund”** | A seller or customer expects an incoming credit and is shown a debit as if it were a receipt step. Some reports describe small real credits that helped build trust. The sender safety check captures the contradictory intent, including for an amount that looks entirely routine. The history signal separately detects a small outbound attempt followed by an unusual jump to the same recipient. The two observations have different data sources. [Marketplace victim report](https://www.reddit.com/r/IsThisAScamIndia/comments/1vfx39r/help_i_lost_9300_in_an_olx_upi_qr_code_scam/) · [NPCI fraud awareness](https://www.npci.org.in/fraud-awareness) |
| **Fake payment proof and retries during a pending payment** | A screenshot or a phone screen can claim success while the receiver has no credit. A delayed first attempt can also lead an honest payer to send a duplicate. The receiver verifies the reference against their authenticated account's ledger. The sender sees a warning for a matching pending payment and can recover the same submission after a lost response. [Fake payment report](https://www.reddit.com/r/Chennai/comments/1qo3e23/psa_got_scammed_using_a_fake_upi_app_please_be/) · [Duplicate payment report](https://www.reddit.com/r/UPI/comments/1sep8ht/how_to_manage_case_of_payment_made_twice_through/) · [NPCI UPI Help](https://www.npci.org.in/uploads/UPI_Help_Brand_Guidelines_86c8c28922.pdf) |
| **Unexpected credit and redirected refund** | Someone who received a real credit reported being asked to send it to a different UPI ID. A transfer to a different destination is a new debit. The sender can raise this concern in safety review. A receiver should verify the original credit and use the bank's support flow. An unexpected credit can also be an honest mistake. [Redirected refund report](https://www.reddit.com/r/LegalAdviceIndia/comments/1teunm2/random_person_sent_me_600_on_upi_and_now_multiple/) · [NPCI MyUPI support](https://www.npci.org.in/product/myupi.html) |
| **Impersonation, remote assistance and compromised devices** | The sender may be pressured by a caller pretending to represent customer support, a bank or an authority. The UI accepts structured reports of pressure or requests for screen sharing. A payment feed alone has no view of a call, app permissions or a device compromise. A future bank integration would need trusted device, session and authorization telemetry. [RBI cyber fraud advisory](https://www.rbi.org.in/scripts/FS_PressRelease.aspx?prid=53185) · [RBI BE AWARE booklet](https://www.rbi.org.in/commonman/Upload/english/Content/PDFs/English%20BEAWARE.pdf) |
| **Concentrated incoming activity and possible money mules** | A newly encountered recipient with several distinct payers in a short burst deserves more scrutiny. Steady merchant traffic can produce a high daily count for legitimate reasons. The simulator now compares the 30-minute concentration to daily activity. To investigate actual pass-through activity, a bank needs an authorized transaction graph, peer groups, confirmed cases and a review process. [Unexpected credit and frozen amount report](https://www.reddit.com/r/LegalAdviceIndia/comments/1rbmmmk/unknown_transaction_happened_in_my_account_around/) · [RBI draft temporary debit hold procedure](https://www.rbi.org.in/scripts/bs_viewcontent.aspx?Id=5170) |
| **Recurring mandates and unexpected debits** | A recurring mandate has its own authorization, payee, amount and schedule. The cited user describes a subscription billing dispute after approving a mandate. An unexpected subscription debit deserves a mandate lookup and review in the originating UPI app. The current simulator handles one-off push payments. A future mandate module needs lifecycle events for creation, modification, pause and revocation. [AutoPay report](https://www.reddit.com/r/UPI/comments/1vv7o3o/upi_mandate/) · [NPCI AutoPay circular](https://www.npci.org.in/uploads/UPI_OC_No_223_FY_2025_26_Enhancement_of_UPI_Autopay_88b38535cb.pdf) |

## How the revised demo makes decisions

- Standard payments still need only a recipient and an amount. Laya receives recipient history, recent attempts, and incoming concentration. Recent small attempts matter when the next amount is large relative to both the attempt and the sender's prior spending. The application records why it routed a payment to review.
- Optional safety choices describe observed circumstances, with no PIN, OTP, chats or screenshots collected. Laya and the investigation panel receive the structured reasons. A safety-reported transfer can be held and returned, and the ledger rejects a release that contradicts those reasons. Fresh attempts to the same recipient inside the demo's 10-minute safety window inherit the warning. That window is a simulator policy and does not extend when a fresh attempt inherits a warning.
- The receipt endpoint requires the receiver's session and checks the destination plus a posted credit. It distinguishes pending, credited and no-credit records. A reference belonging to another receiver gets the same result as an unknown reference.
- The synthetic scenario suite covers ordinary low-value and recurring payments, high-day-volume recipients with steady traffic, concentrated bursts, small-to-large jumps, and four sender-reported coercion cases. Before changing bank policy, evaluate legitimate and scam-labelled cohorts, calibration, latency and false holds by transaction type and customer segment. A model decision or customer suspicion is separate from verified fraud ground truth.

For suspected financial cyber fraud, contact the bank through an official channel and report promptly through 1930 or the National Cyber Crime Reporting Portal. Keep the payment reference for the report. [National Cyber Crime Reporting Portal](https://cybercrime.gov.in/Webform/Crime_NodalGrivanceList.aspx)
