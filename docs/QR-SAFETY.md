# Protecting shops from swapped QR codes

## The problem

A scammer pastes their own QR code over a shop's code. Customers pay the scammer, and the shopkeeper finds out later. Police have reported cases in [Khajuraho](https://www.freepressjournal.in/amp/bhopal/fraudsters-replace-qr-codes-of-dozens-shopkeepers-to-redirect-payment-in-their-bank-accounts-in-mps-khajuraho), [Mumbai](https://www.lokmattimes.com/mumbai/mumbai-man-replaces-qr-codes-at-shops-diverts-customer-payments-to-his-account-arrested-a522) and [Delhi](https://thenewsmill.com/2025/12/delhi-police-crack-qr-code-tampering-based-cyber-fraud-case/). Individual payments are small and look normal, so amount checks and reviewers cannot catch them.

## What the app does

| Moment | Protection |
| --- | --- |
| Customer scans at a listed shop | The server compares the account behind the code with the shop's registered accounts. A mismatch cannot be paid. The customer can pay the shop directly. |
| Customer scans at an unlisted place | The app shows the real account name in large text and asks the shopkeeper to confirm it. The name printed inside a code is never trusted. |
| Another account's code is scanned at a shop | The shopkeeper sees an alert with that account's name until a clean check. |
| Shopkeeper opens in the morning | They point the phone at the counter. A tick or cross appears and is read aloud. |
| Customer says they have paid | The shop's phone can announce each real credit, which also exposes fake payment screenshots. |
| One account's code appears at several shops, or a shop confirms a swap | Every payment to that account goes to review, including small ones. |
| Code asks for approval of a collect request, opens a website, repeats a field or uses look-alike letters | Rejected with a plain explanation. |

Results are shown and spoken in English, Hindi or Telugu. If the phone has no voice for a language, the app says so.

## Abuse and edge cases covered

- A single customer scan cannot mark an account as suspicious. It needs a shop's own check or two different shops.
- A scan works once, for ten minutes, for the account it found. The server repeats the check when paying.
- Checks are limited to 30 a minute. Records are deleted after 90 days.
- A mismatch at an honest shop, such as a relative's code, is stopped too. The customer can still pay the registered account.

## What it cannot do yet

- It protects only customers whose app has this check. A customer using another UPI app is unprotected, though the shop's own check and spoken credits still help.
- The customer chooses the shop from a list. A real app would suggest nearby registered shops from the phone's location.
- Shop registration must be verified in person or by the acquiring bank. A scammer who registers a shop first would defeat it.
- If a customer picks "Another shop or person" and confirms a wrong name, the payment continues to the normal checks.
- The spoken credit needs the page open, sound on and a connection. A dedicated soundbox is more dependable.
- The camera needs HTTPS or `localhost`. Photo and typed input work elsewhere.
- Counts of affected shops use one simulated payer. A real service must count distinct customers.
- Native speakers have not checked the Hindi and Telugu wording, and no shopkeeper has tried the screens.

## Test it

`python -m unittest tests/test_qr_safety.py` covers the rules. `node tests/browser_qr.cjs` reads real QR images in Chrome. Set `QR_CAMERA=1` with ffmpeg installed to include a simulated camera.
