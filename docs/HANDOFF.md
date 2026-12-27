# UPI Fraud Monitor — project handoff

## Current status

The React, Python and SQLite UPI simulator supports sender, receiver and bank workflows, with Laya screening, six advisory AI reviewers, and CopilotKit OpenBot case playback. The latest application implementation is in commit `4aadee1`, integrated with the previous GitHub publication history by `976e96d`. The active screening policy is `activity-v2`.

The project demonstrates fraud-risk decisions and simulated payment accounting. Its research focus is selective, evidence-grounded multi-agent review and the trade-off between interception, unnecessary holds, latency and model usage. It uses a single simulated payer, synthetic transaction history and simulated balances.

## Run and develop

From the repository root in Windows PowerShell 5.1 or PowerShell 7, with Docker Desktop running:

```powershell
.\openbot\setup.ps1 -Start
```

The setup prints the application address (normally http://127.0.0.1:8000). It creates local configuration and demo sign-ins in the ignored `data/` directory. Use the instructions in [README](../README.md) and the [environment template](../openbot/env.example) to configure provider credentials. First startup may download the pinned Laya checkpoint. Sign in with the bank demo account, then use the account switcher to inspect sender and receiver views.

For local development and isolated checks:

```powershell
npm ci
npm run build
python -m unittest discover -s tests -v
python tests/replay_payments.py
python tests/replay_decisions.py
```

For browser smoke tests, install or make Playwright available to Node, use an installed Chrome browser, and run `node tests/browser_smoke.cjs` after building. The test starts its own loopback server with temporary credentials and a temporary ledger. Set the `PYTHON` environment variable to the Python executable if necessary.

## Architecture

```mermaid
flowchart TD
    A[Sender or recipient view] --> B[Python HTTP API and session]
    B --> C[Admission, limits and safety rules]
    C --> D[Atomic SQLite ledger]
    C --> E[Screening queue and Laya]
    E -->|Clear| D
    E -->|Hold| F[Coordinated specialist review]
    F -->|Review requirements impossible| G[Return reservation]
    F -->|Review requirements satisfied| H[Final Laya decision]
    H -->|Release approved| I[Cancellation window]
    H -->|Return| G
    I --> D
    G --> D
    D --> J[Receiver verification and bank case evidence]
    J --> K[OpenBot case playback]
```

| Area | Main files |
| --- | --- |
| HTTP endpoints, worker lifecycle and sessions | [app.py](../app.py), [demo_auth.py](../demo_auth.py) |
| Ledger, reservations, idempotency, reports and leases | [payments.py](../payments.py), [autonomous_store.py](../autonomous_store.py), [operations.py](../operations.py) |
| Laya screening and final decision policy | [laya_decisions.py](../laya_decisions.py), [laya_service/server.py](../laya_service/server.py) |
| Reviewer coordination and hosted model calls | [orchestration.py](../orchestration.py), [hosted_agent.py](../hosted_agent.py), [specialists.py](../specialists.py) |
| Case playback and UI | [openbot_bridge.py](../openbot_bridge.py), [ui.jsx](../web/ui.jsx) |
| Local and HTTPS deployment | [compose.openbot.yml](../compose.openbot.yml), [compose.pilot.yml](../compose.pilot.yml), [pilot runbook](PILOT-DEPLOYMENT.md) |

## Completed work and important decisions

- Sender reports can halt pending payments to a recipient without creating a transfer. Pending reservations return atomically, and reports temporarily pause further payments to that recipient.
- Confirmed retries go through screening with an idempotent link to the original reversal. The HTTPS pilot disables confirmed retries.
- Each reviewer has a distinct role and evidence. The orchestrator returns a payment when an assessment is unavailable or two specialists object. Release of a held payment requires all six assessments, the coordinator’s support, fewer than two specialist objections and no sender report, then the sender cancellation window ([evidence](PIPELINE-COMPARISON.md)).
- Small payments use activity checks before the direct admission path. Screening incorporates sender activity, repeated payments, recipient concentration and relevant historical context.
- Bank case evidence includes corresponding half-hour traffic over the previous seven days when a recipient burst is detected. This context supports investigation into legitimate merchant activity.
- The pinned Laya model is `convaiinnovations/laya` at revision `e333cb7c823cd1787276228260f56d02fbf5180b`. Its learned parameters and screening thresholds remain unchanged. Improvements concern evidence and the surrounding decision policy.

## Last recorded validation

The 26 December 2026 run reported **119 passing Python regression tests** and successful Chrome smoke tests for mobile, desktop and bank interfaces. These checks used isolated simulated ledgers.

| Synthetic screening evaluation | Previous policy | `activity-v2` |
| --- | ---: | ---: |
| Risk-labelled payments credited (240 total) | 67 | 4 |
| Risk-labelled payments held | 113 | 176 |
| Risk-labelled payments stopped by reports | 60 | 60 |
| Ordinary payments held (300 total) | 18 | 18 |
| Ordinary payments credited | 282 | 282 |

The paired replay reused archived Laya scores. A separate stress replay that always supplied a 99% clear recommendation reduced risk-labelled credits from 66 to 6. These cases measure screening behavior. Held payments still require final review, and the synthetic labels cannot establish detection accuracy on genuine UPI traffic.

The archived 540-case score file and paired baseline outputs are available in the original local project's ignored data directory. The names and exact replay commands are recorded in [DECISION-POLICY.md](DECISION-POLICY.md). The stress generator and its runner are tracked in Git and can run without the archived dataset. Provider credentials, private databases, model caches and local benchmark outputs are excluded from version control.

## Remaining work

1. Follow the [real-world readiness list](REAL-WORLD-READINESS.md). Pilot the QR check first.
2. Evaluate the complete screening-to-settlement pipeline using independently labelled, time-separated cases, including real merchant traffic patterns. Measure missed fraud, unnecessary holds, latency and reviewer cost.
3. Test the larger review workload under concurrent traffic and provider outages. The paired replay produced 63 additional holds, so review capacity matters.
4. Improve independent evidence for ambiguous holds, including trusted merchant, device and bank context if an authorized partner can provide it. Model agreement alone cannot establish payment intent.
5. Before any real payment deployment, complete a partner integration and production validation. The current ledger, cancellation windows and safety reports operate inside the simulator.

## Supporting documents

- [Project journey: the start, the changes, the mistakes and the direction](PROJECT-JOURNEY.md)
- [Trained risk score, evaluation and limitations](RISK-SCORING.md)
- [Comparison of rules, Laya and reviewers](PIPELINE-COMPARISON.md)
- [Swapped QR code protection](QR-SAFETY.md)
- [Counter check for real UPI codes, with a trial guide](COUNTER-CHECK.md)
- [What is missing for real-world use](REAL-WORLD-READINESS.md)

- [Payment architecture, usage scenarios and trade-offs](PAYMENT-FLOW.md)
- [Decision policy and paired evaluation](DECISION-POLICY.md)
- [Earlier benchmark and its methodology](PAYMENT-BENCHMARK.md)
- [Backend audit and regression history](BACKEND-AUDIT.md)
- [UPI fraud literature and research context](UPI-FRAUD-RESEARCH.md)
- [HTTPS pilot runbook](PILOT-DEPLOYMENT.md)
