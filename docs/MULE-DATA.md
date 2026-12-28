# Testing our warning signs on data we did not invent

On 28 December 2026 our signs about a recipient were tested on [RBIH-NFPC-Phase-2](https://www.kaggle.com/datasets/abhyudayrbih/rbih-nfpc-phase-2), published by the Reserve Bank Innovation Hub under CC BY-NC-SA 4.0. **The data is synthetic.** Its authors built it from real mule-account patterns and added deliberate label errors. It is independent of this project, which makes it a better test than our own payments. It is not proof of how the rules work on real accounts.

## Method

- A random 40 of the 396 transaction files, holding whole accounts: 20 to learn from and 20 kept unseen. The last file holds extra activity for accounts across the dataset, so it was joined to all of them.
- A decision was made each time a new payer sent a UPI credit. Signs used only what happened before that moment.
- Signs and pass marks were fixed first. To **return** a payment, half of flagged accounts must be mules. To **ask** the payer, flagged accounts must be at least twice as likely to be mules, at the low end of a 95% interval.

## Result

| Sign | Learn: 4,635 accounts, 129 mules | Unseen: 4,626 accounts, 123 mules | Decision |
| --- | --- | --- | --- |
| Account under 30 days old, payment above ₹200 | 1.0 times as likely | 0.8 times | **Removed.** It hit 79% of honest accounts |
| Unused for 90 days, then active | 6 of 7 were mules | 4 of 5 were mules | **Added, but it only asks the payer** |
| Money leaves within a day | 2.6 times (1.8 to 3.6) | 2.7 times (1.8 to 3.8) | Just missed the mark |
| Many credits just under ₹50,000 | 2.4 times (0.5 to 4.9) | 2.1 times (0.0 to 4.9) | Not used |
| Phone number changed in 30 days | 11 times (0 to 23) | 9.6 times (0 to 21) | Too few accounts to tell |
| Burst of new payers in 30 minutes | No accounts | 2 accounts | Could not be tested. Kept, because it only asks |

A later check found no payment size at which new accounts were riskier. They were 0.3 to 0.6 times as likely to be mules as older ones.

## What changed in the app

- **A new account is no longer returned or questioned for its age.** The age is still shown if the payer is being asked for another reason.
- **A woken account is questioned.** It passed the mark for returning payments, but on only 12 accounts. Real people also go back to old accounts.

## What this costs, and what stays uncertain

- **On our own 160 invented payments the rules now stop 48 of 80 risky payments, down from 65.** They return 11 of 80 ordinary ones, down from 14. That gap comes from our assumption that most scams go to new accounts. This data does not support it, and only real cases can settle it.
- Large first payments are still questioned, whatever the account's age.
- Labels mark accounts, not payments, so an honest payment to a mule counts as risky.
- More than half of honest first payments in this data go to new accounts, probably because of how it was made. A real service may differ.
- The woken-account sign finds only about 4% of mules.

## Mistakes

- An earlier note here called this real bank data. The dataset page says it is synthetic.
- The first run treated the last file as an ordinary slice and gave a wrong result. Its mule rate of 9.4% did not match the known 2.8%, so it was discarded.

## Repeat it

Put `accounts.parquet`, `train_labels.parquet` and the chosen transaction files in `data/rbih/`, with a `split.json` listing them under `learn`, `unseen` and `added`. Then run `python tests/evaluate_rbih.py learn` and `unseen`. It needs pandas and pyarrow.
