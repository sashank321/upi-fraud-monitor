# UPI Fraud Monitor

A simulated UPI workspace with React, React Bits, SQLite, hosted NVIDIA models, and CopilotKit OpenBot. The upstream Laya decision engine runs locally on CPU. It screens transfers of ₹250 or more and decides whether to settle or reverse after a six-agent investigation. [Laya source](https://github.com/NandhaKishorM/laya)

## Run the workspace

Start Docker Desktop, then run this from the project directory in PowerShell 7.

```powershell
.\openbot\setup.ps1 -Start
```

Open the workspace address printed by setup. The default is `http://127.0.0.1:8000`. For the same-network demo, `UPI_BIND_IP` in the private configuration contains the host’s Wi-Fi IPv4 address. First startup downloads the pinned checkpoint and waits for Laya to load. Docker keeps the model cache in a named volume.

Sign in as `bank` using its password from `data/demo.signins.json` and leave **Remember me** selected. The top-right picker or **Ctrl+K** switches between Bank, Sender, and each Receiver profile in that browser. The remembered cookie lasts up to one year. **Log out** immediately revokes the session. Dedicated sender and receiver credentials open only their own screens.

## Follow a payment

1. Switch to Sender and submit a transfer. The receipt shows screening, a hold when applicable, and the outcome.
2. Switch to Bank operations and select the transfer. Its case conversation shows each agent’s recommendation, the receiving agent, and the model ID.
3. Use **Watch in OpenBot**, then paste the supplied `Watch <case ID>` prompt into Laya Case Monitor. `Watch` streams arriving turns and the outcome. `Review <case ID>` replays the messages already stored.
4. Switch to the receiver to see credited funds. A reversal returns the reservation to the sender.

To retry a reversed payment, open **Sender → Outgoing payments → Retry payment**, re-enter the original amount, and confirm that you recognise the recipient. The demo creates a new settled payment for that same amount and recipient without running the model again. Bank operations links the two payment records. A confirmation can settle only once and requires sufficient available balance.

To replenish the demo sender, sign in as Bank, select **Reset sender balance**, and confirm the reset to ₹100,000. The Bank page records the reset and keeps all payment history and receiver balances. Wait for any reserved funds to settle or reverse first.

## Sender payment controls

Transfers below ₹250 can post during admission. This route skips model screening and the screening queue. Sender limits, Stop Switch, balances, idempotency and the rolling aggregate limit for small payments still apply. A sender-reported safety concern, including a recent report for the same recipient, returns the reservation without calling a model. Exactly ₹250 enters the model pipeline.

- While a transfer is pending, select **Cancel payment** and confirm. The sender gets the reservation back if the cancellation commits before the receiver credit. Bank operations and OpenBot record the cancellation. A new transfer after a sender cancellation goes through screening.
- **Pause outgoing payments** turns on the Stop Switch for new transfers and confirmed retries. Open **Outgoing payments** to cancel an existing pending payment. To resume new payments, confirm with the password used to sign in. The simulator waits 60 seconds and lets you keep the pause active during that time.
- **Edit limits** sets a maximum per payment, a total limit per day, and a separate daily limit for each recipient. Confirm changes with your sign-in password. Limits count current reservations and today's posted debits, including confirmed retries. Daily totals use midnight India time. Cancellation or reversal releases the reserved amount and frees room under a limit.

When an investigation supports release, the sender has 20 seconds from that decision to cancel. A review that finishes too late to offer the full window returns the reservation. Routine payments continue to settle immediately after screening. The cancellation window and resume delay are demo settings for simulated funds.

Model screening uses the sender’s history with that recipient and recent activity. It keeps the last ten minutes separate from the usual payment amount, so a burst cannot immediately redefine what counts as normal. It checks unusually large transfers, small attempts followed by a sharp spending jump, and concentrated incoming bursts at unfamiliar recipients. Bank operations shows the model response and why the screening rules held a payment.

On Sender, open **Worried this might be a scam?** to report pressure, pay-to-receive prompts, redirected refunds, or requests for remote access. A safety report holds the simulated transfer for review and prevents its release through the confirmed retry control. On Receiver, use **Verify a payment** with the reference from Sender's outgoing history to confirm a ledger credit. The [UPI fraud research notes](docs/UPI-FRAUD-RESEARCH.md) explain the source evidence, protections, and data needed for more coverage.

On a hold, the Investigation Coordinator and five specialists publish advisory assessments with evidence citations. The three parallel specialists review the facts before seeing other reviewers’ recommendations. Laya receives the recorded facts and typed votes. Release requires all six assessments and affirmative recommendations from at least four reviewers. The ledger checks for new safety reports immediately before credit. Expiry or an unavailable decision engine returns the reservation. The model probabilities and screening cutoffs still need validation on independently labelled UPI data. [Backend audit](docs/BACKEND-AUDIT.md)

## Private configuration

Run `.\openbot\setup.ps1` without `-Start` to create `data/openbot.env`. Provide the coordinator’s NVIDIA key in `UPI_LLM_API_KEY` and the CopilotKit project key in `CPK_INTELLIGENCE_API_KEY`. Put the five other NVIDIA keys in the `UPI_AGENT_…_KEY` variables from [the template](openbot/env.example). Laya uses a public checkpoint and needs no API key. Model assignments appear under **How it works**.

The setup script generates separate installation and internal bridge tokens. The bank gateway checks the bank session before opening OpenBot. The private agent gateway authenticates OpenBot’s reads of case events. To revisit a payment in OpenBot, use **Watch in OpenBot** in that payment’s evidence panel.

The team demo uses simulated funds and local HTTP. Provider credentials, demo passwords and SQLite files stay in the Git-ignored `data/` directory.

## HTTPS pilot

The [pilot deployment runbook](docs/PILOT-DEPLOYMENT.md) covers the HTTPS profile, separate account sessions, readiness monitoring, and verified ledger backups. Bank operations includes an on-demand reconciliation and queue check. The pilot uses simulated funds and a dedicated database.

## Local development

```powershell
npm ci
npm run build
python -m unittest discover -s tests -v
```

With the Docker demo running, run the labelled scenario check against the actual deployed model without writing to the live ledger:

```powershell
Get-Content tests/evaluate_screening.py -Raw | docker compose --env-file data/openbot.env -f compose.openbot.yml exec -T upi-monitor python -
```

Use the Docker startup command above for the full local payment flow. For a host-only Python run with `.\run-demo.ps1`, provide the Laya service on loopback port 8090.

[React Bits and other interface sources](UI-LICENSES.md)
