# Is this ready for real life?

**No. It is a tested simulator that could support a supervised pilot with a licensed partner. It must not handle real money.** It has never connected to a bank or to UPI, and it has never been tested on real fraud.

## Problems people face, and where this project stands

| Real problem | Status |
| --- | --- |
| Shop QR code replaced by a scammer's | **A real-code [counter check](COUNTER-CHECK.md) is ready for a small supervised trial.** The payment-blocking part works only in the [simulator](QR-SAFETY.md) |
| Fake payment screenshot shown to a shopkeeper | **Built.** Reference check and spoken credits |
| "Scan this to receive money", collect requests | **Built.** Rejected, with a spoken reminder that scanning only sends money |
| Shop does not notice that payments stopped | **Built, tested on invented shops.** Finds a full swap the same day at shops with about 40 or more payments a day. Weak for smaller shops |
| Low literacy, different languages | **Partly.** The shop card and QR checks use symbols and voice in three languages. Sign-in and the other screens are in English |
| Stolen phone or account takeover | **Simulated evidence only.** Needs real device data |
| Mule accounts and accounts with scam reports | **Simulated evidence only.** Needs bank or national fraud data |
| Victim tricked into paying from their own phone, known account, clean recipient | **Weak.** A rule warning above ₹20,000 always returns the money. Smaller payments can pass |
| Splitting money into small payments | **Partly.** Rolling limits and pattern rules. In testing, 2 of 8 such cases were credited |
| Double tap, lost connection, app closed while paying | **Built and tested.** One request key gives one payment |
| Reviewer or model outage | **Built.** Money is returned, which can inconvenience honest users |
| Honest payment from a new phone | **Too strict.** It is returned. A real app should ask the sender to confirm again |
| Money already sent to a scammer | **Not possible here.** In India, call 1930 or use cybercrime.gov.in quickly |

## What must happen before real use

These cannot be solved in this repository.

1. **A licensed partner.** Only a bank or approved payment provider can move UPI money or hold a payment. Whether a payment may be held for review at all needs their legal advice.
2. **Real evidence.** Device recognition, account age and scam reports are invented here. The measured improvement depends on them.
3. **Proof on real cases.** Run silently beside real payments, with confirmed fraud labels, before any decision affects a customer.
4. **Privacy.** Payment facts go to outside AI providers. Real customer data needs consent, a contract and a review under India's data protection law, or models hosted by the partner.
5. **Verified shop registration**, and a way for a shop to update its account safely.
6. **Independent security testing**, individual staff logins with a second factor, audit records that cannot be altered, and people on call.
7. **Scale.** One server, one database file and one screening model. It admits eight unsettled payments at a time. UPI needs answers in seconds, and a reviewed payment takes about 30 to 50.
8. **A complaints route** with a person who can overturn a decision.
9. **Trials with real shopkeepers and customers**, including people who do not read, and native speakers checking every message.

## A sensible next step

Shop protection is the best part to pilot first. It needs no AI and moves no money. The [counter check](COUNTER-CHECK.md) works with real codes and needs no registration, so it can be tried first. The payments-stopped warning also needs their payment records from a bank or provider. Measure how often a check is wrong, whether shopkeepers use it daily, and whether customers understand the warning.
