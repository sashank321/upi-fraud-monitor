# Protecting shops from swapped QR codes

## The problem

A scammer pastes their own QR code over a shop's code. Customers pay the scammer, and the shopkeeper finds out later. Police have reported cases in [Khajuraho](https://www.freepressjournal.in/amp/bhopal/fraudsters-replace-qr-codes-of-dozens-shopkeepers-to-redirect-payment-in-their-bank-accounts-in-mps-khajuraho), [Mumbai](https://www.lokmattimes.com/mumbai/mumbai-man-replaces-qr-codes-at-shops-diverts-customer-payments-to-his-account-arrested-a522) and [Delhi](https://thenewsmill.com/2025/12/delhi-police-crack-qr-code-tampering-based-cyber-fraud-case/). Individual payments are small and look normal, so amount checks and reviewers cannot catch them.

## Protection for the shopkeeper

This comes first, because it works whichever app the customer uses.

| Protection | How it works |
| --- | --- |
| Payments have stopped | Compares the last 3, 6, 12, 24 and 48 hours with the same hours on earlier days. A silent till raises a spoken warning. One tap says the shop is closed today. |
| Counter check | The shopkeeper points the phone at the counter code and sees a tick or a cross. The code shown on the phone's own screen is refused, so it cannot stand in for the counter. |
| Spoken payments | Each real credit is announced. No sound means no money, whatever the customer's screen shows. |
| Daily reminder | The card asks for a counter check each day, and says so aloud when voice is on. |

The whole card is shown and spoken in English, Hindi or Telugu. Dangers repeat every two minutes while voice is on.

## The daily shop sign

Each shop gets a picture and a number, such as an apple and 81. It changes every day and nobody has to choose it. A customer sees the sign of the account they paid, and only after the money arrives.

- **Same sign:** the money reached this shop today.
- **Different sign:** the money went to someone else. One button opens the counter check.

The owner's own phone comes first. The sign is for when it is away, busy or offline. The [research page](UPI-FRAUD-RESEARCH.md) explains the study behind it, the measurements and the limits.

## Helper phones

An owner can add up to five phones for family or workers. Each needs a six-digit code that works once for ten minutes. A helper hears payments arrive, sees warnings and can check the counter. They cannot see the balance or daily total, and cannot send money. The owner can remove a phone at once, and access ends after 30 days.

## Protection for a customer using this app

The server compares the account behind a scanned code with the shop's registered accounts. A mismatch cannot be paid. At an unlisted place, the app shows the real account name and asks the shopkeeper to confirm it. Collect requests, websites, repeated fields and look-alike letters are refused.

## How well the quiet warning works

Measured with `tests/evaluate_quiet_shop.py` on 360 invented shops that were not used for tuning. The whole code was swapped at 11:00.

| Usual payments a day | Days with a false alarm | Found within 3 days | Found the same day | Typical delay | Found when half the payments are lost |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 2 of 420 | 46 of 60 | 1 | 47 hours | 5 of 60 |
| 10 | 1 of 420 | 59 of 60 | 7 | 24 hours | 7 of 60 |
| 20 | 2 of 420 | 60 of 60 | 44 | 9 hours | 6 of 60 |
| 40 | 2 of 420 | 60 of 60 | 60 | 6 hours | 20 of 60 |
| 80 | 2 of 420 | 60 of 60 | 60 | 3 hours | 14 of 60 |
| 150 | 0 of 420 | 60 of 60 | 60 | 3 hours | 9 of 60 |

- **Very small shops learn late.** At five payments a day the warning takes about two days and misses some shops. They still need the counter check and spoken payments.
- **It usually misses a partial swap,** such as one of two codes on the counter. The daily shop sign below is meant to cover this.
- It needs ten days of history and allows for a regular weekly holiday. An unplanned closure or a network failure can still cause a false alarm.

The shops are invented, with random daily swings. Real shops will differ.

## Attacks it was tested against

- Customers cannot make an account look suspicious, however many scan. Two different shops must each confirm it with their own check.
- One customer's scan gives the shop a gentle notice. An alarm needs the shop's own check or three different customers.
- Limits of 30 checks a minute apply per person, so nobody can block another shop.
- An alert closes only after a genuine counter scan and the shopkeeper's answer that every code was checked.
- A scan works once, for ten minutes, for the account it found. The server repeats the check when paying.

## What it cannot do yet

- **The quiet warning needs the shop's payment records.** Only its bank or payment provider can supply them.
- It takes the shopkeeper's word that every code was checked.
- Two dishonest shops acting together could still accuse an account. The result is a review, not a block.
- The simulator has one customer login, so the three-customer alarm is covered by automated tests only.
- Shop registration must be verified in person or by the bank. A scammer who registers first would defeat it.
- Voice needs the page open, sound on and a connection. A dedicated soundbox is more dependable. Some phones have no Hindi or Telugu voice.
- The camera needs HTTPS or `localhost`. Photos and typed codes work elsewhere.
- Sign-in, payment history and some error details are still in English.
- Native speakers have not checked the Hindi and Telugu, and no shopkeeper has tried it. Tests used clean images, without glare or torn stickers.

## Test it

`python -m unittest discover -s tests -p "test_qr_safety.py"` covers the rules and attacks. `node tests/browser_qr.cjs` reads real QR images in Chrome. Set `QR_CAMERA=1` with ffmpeg installed to include a simulated camera.
