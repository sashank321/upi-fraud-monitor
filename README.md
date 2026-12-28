# UPI Fraud Monitor

A working prototype that shows how to protect people from UPI payment scams in India, with a focus on small shopkeepers and people who find apps hard to read.

**It uses simulated money and is [not ready for real payments](docs/REAL-WORLD-READINESS.md).** One part works with real codes today: the [counter check](https://sashank321.github.io/counter-check/), a small offline phone app that tells a shopkeeper whether the QR code on their counter is still theirs.

| The payer is asked | The shop is warned | The counter code is checked |
| --- | --- | --- |
| ![A payment screen asks whether someone is telling the payer to send money](docs/images/payer-question.png) | ![A shop card in Hindi warns that payments have stopped](docs/images/shop-card-hindi.png) | ![The counter check app in Telugu shows today's check is done](docs/images/counter-check-telugu.png) |

## What it does

- **Asks the question a computer cannot answer.** Before an unusual payment, the payer sees why it is unusual and is asked if someone is telling them to pay. If they are unsure, the app tells them to stop.
- **Slows large, unusual payments instead of refusing them.** They wait before credit and can be cancelled or reported.
- **Catches swapped shop QR codes.** A code that belongs to someone else cannot be paid here, and the shopkeeper can check their own counter.
- **Notices when a shop's payments stop,** whichever app customers use.
- **Gives each shop a daily sign.** A customer's paid screen shows the shop's picture and number for today. A different sign means the money went to someone else. [See it](docs/images/shop-sign.png)
- **Lets a family member or worker help.** Their phone hears payments arrive but never shows the balance.
- **Teaches by practice.** Six short spoken stories, half of them genuine, for shops and payers.
- **Explains every returned payment,** and shows what to do if money has already gone to a scammer.
- **Works in English, Hindi and Telugu,** with voice where the phone supports it.

Behind this is a Python server with no third-party packages, a SQLite ledger that is checked for balance, and a React interface.

## What testing showed

On 160 invented payments that were not used for tuning:

| Version | Risky stopped | Ordinary returned |
| --- | ---: | ---: |
| Original rules | 21 of 80 | 55 of 80 |
| Six AI reviewers with new evidence | 64 of 80 | 11 of 80 |
| One simple rule with the same evidence | 66 of 80 | 14 of 80 |

**Better evidence helped. More AI did not.** So fixed rules decide every payment at once. Bank staff can ask six AI reviewers for a second opinion, which cannot change a decision or move money. The evidence is invented and largely drives these numbers. [Method and limits](docs/PIPELINE-COMPARISON.md)

**Independent data then removed one of our rules.** On synthetic data from the Reserve Bank Innovation Hub, new accounts were no likelier to belong to scammers, so the app no longer returns payments to them. On our own payments the rules now stop 48 of 80 risky ones and return 11 of 80 ordinary ones. [Why we accepted that](docs/MULE-DATA.md)

In a separate simulation, the payments-stopped warning found a fully swapped code within three days at 59 of 60 shops with ten payments a day, and usually missed a swap that took only half the payments. The daily sign is meant to cover that gap. [Details](docs/QR-SAFETY.md)

## Run it

You need Docker Desktop, Node.js and Python 3.12 or later.

```powershell
.\openbot\setup.ps1
```

This creates `data/openbot.env`. Add an NVIDIA API key as `UPI_LLM_API_KEY` and the other keys listed in [the template](openbot/env.example), then start:

```powershell
.\openbot\setup.ps1 -Start
```

Open <http://127.0.0.1:8000> and sign in as `bank` with the password from `data/demo.signins.json`. Then try:

1. **Sender:** send ₹45,000 to Campus Canteen and answer the question.
2. **Sender:** choose **Scan a shop's QR code**, then **A scammer's code pasted over it**.
3. **Receiver:** turn on voice and show the example of payments stopping.
4. **Sender:** pick a reported account under **Simulated situation**. Then open the payment in **Bank operations** and choose **Ask six AI reviewers**.

![Bank operations shows why the rules returned a payment](docs/images/bank-review.png)

## Documents

| Read this | For |
| --- | --- |
| [Project journey](docs/PROJECT-JOURNEY.md) | What existed at the start, what changed, and the mistakes |
| [Real-world readiness](docs/REAL-WORLD-READINESS.md) | What is missing before real use |
| [Independent data test](docs/MULE-DATA.md) | Which warning signs held up on data we did not invent |
| [Counter check](docs/COUNTER-CHECK.md) | The phone app and a guide for trying it with shopkeepers |
| [Using the simulator](docs/USING-THE-SIMULATOR.md) | Every screen, setting and developer command |
| [Research](docs/UPI-FRAUD-RESEARCH.md) | The studies behind the design, and which ideas failed our tests |
| [How decisions are made](docs/PAYMENT-FLOW.md) | Payment flow, rules and AI second opinions |

## Test it

```powershell
npm ci
npm run build
npm run test:counter
python -m unittest discover -s tests
```

GitHub runs these on every push. The browser tests in `tests/browser_*.cjs` also need Playwright and Chrome.

[Interface sources and licences](UI-LICENSES.md)
