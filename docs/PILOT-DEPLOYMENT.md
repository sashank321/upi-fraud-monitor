# UPI Fraud Monitor pilot

The pilot is a single-node deployment for invited testers using simulated funds. It runs the same Laya screening and six-agent review as the LAN demo, with a separate ledger and separately assigned credentials. The bank can inspect live agent messages and reconcile the ledger. Payments of ₹250 or more enter model screening. Smaller payments are subject to admission controls and a ₹2,500 rolling limit across recipients in ten minutes. A safety report can return funds at either stage.

## Start the pilot

Install Docker Compose and build the UI with `npm ci` and `npm run build`. Choose a canonical HTTPS address and obtain a certificate that browsers trust for that hostname. Compose binds to loopback on port 8443 by default. For remote testers, set an explicit private bind address and scope access through a private network or VPN.

Create dedicated pilot sign-ins with `python -c "from demo_auth import load_demo_passwords; load_demo_passwords('data/pilot.signins.json')"`. Distribute each account’s password privately to its owner. The pilot application runs as UID/GID 10001 in its container. On Linux, make the sign-ins file readable by that identity while restricting other users’ access. Keep the TLS private key, pilot credentials, and model keys in protected storage.

Set these values in your shell or your private Compose env file.

| Setting | Example or purpose |
| --- | --- |
| `UPI_PILOT_URL` | `https://pilot.example.com:8443`, the exact browser origin |
| `UPI_PILOT_PORT` | `8443`, the host port for TLS |
| `UPI_PILOT_BIND_IP` | `127.0.0.1` by default |
| `UPI_PILOT_TLS_CERT` | PEM certificate including the required chain |
| `UPI_PILOT_TLS_KEY` | PEM private key for the certificate |
| `UPI_PILOT_SIGNINS_FILE` | `./data/pilot.signins.json` |
| `UPI_LLM_*` and five specialist keys | Hosted investigation configuration from [the environment template](../openbot/env.example) |

```powershell
docker compose --env-file data/pilot.env -f compose.pilot.yml up --build -d --wait
```

Allow time for the first Laya checkpoint download. The gateway exposes HTTPS and sign-in rate limiting. The payment and model processes remain on private container networks. The pilot uses an eight-hour, browser-session cookie and separate account sign-ins. Balance resets and sender-confirmed bypasses remain available in the LAN demo profile.

## Operate and verify

- Before replacing a running deployment, verify an online backup and start the new images in an isolated Compose project. Run `python -m unittest discover -s tests -q` from the project root and `Get-Content -Raw tests/evaluate_screening.py | docker compose --env-file data/pilot.env -f compose.pilot.yml exec -T upi-monitor python -u -` against the isolated stack. Check an ordinary payment through to a verified receipt and a held payment through to its final ledger outcome. The labelled cases are synthetic and exercise known decision paths.
- Probe `GET /readyz` from the configured origin. It returns 200 when the database is readable, the pinned Laya checkpoint responds, and the queue can accept payments. It returns 503 when one of those checks fails. A readiness probe does not call hosted model APIs or validate their credentials. Check a full held case after provider key or model changes.
- In **Bank operations → Ledger reconciliation**, compare account balances to the payment journal, check reserved funds against in-flight payments, and review queue depth and oldest payment age. A full queue returns 503 with `Retry-After` to new submissions. Fetching the outcome with an existing request ID remains available.
- One worker screens new payments. Two other workers investigate holds and share a final-decision slot on the local model. Hosted review delays leave the screening worker available while the queue has capacity. The pilot admits up to eight unsettled payments across both stages.
- Sender reports stop pending payments to the selected recipient, even with a full queue. Only payments with a concern about the phone or recipient account go to review. Three specialists each check one area, two advocates argue opposite cases, and the coordinator decides. The worker returns funds when an assessment is unavailable, two specialists object, or the coordinator does not support release. Laya adds an advisory final choice. Before credit posts, the ledger checks again for a safety report.
- The pilot checks SQLite integrity, expected debit and credit postings, and payment state before starting its workers. If startup reports a failed ledger verification, investigate the discrepancy or restore a verified snapshot before reopening payments. Account totals can balance even when a posting went to the wrong recipient.
- Inspect sender cancellations in the bank case conversation. The payment control history records each pause, resume request and limit change with its actor and saved settings. Pause and limits apply at debit admission, including confirmed retries in the LAN demo. The simulator uses password confirmation for resuming and changing limits, with a 60-second delay before newly initiated payments can resume.
- Watch readiness failures, sustained queue growth, expiry and refund counts, failed hosted assessments, and disk space. Investigate any reconciliation mismatch immediately. For risk quality, use independently labelled payments and measure false holds, fraud recall, and p95 decision latency by amount, recipient familiarity, and traffic bursts. Treat a model-directed reversal as a decision, separate from a confirmed fraud label.

## Back up and restore

Run an online backup while the service is up. The backup command makes a consistent SQLite snapshot, removes browser sessions from the copy, and verifies database integrity and ledger balances before publishing the file. Use a fresh filename for every snapshot.

```powershell
docker compose --env-file data/pilot.env -f compose.pilot.yml exec -T upi-monitor python /app/operations.py /app/data/demo.sqlite3 --backup /app/data/backup-001.sqlite3
docker compose --env-file data/pilot.env -f compose.pilot.yml cp upi-monitor:/app/data/backup-001.sqlite3 data/backup-001.sqlite3
python operations.py data/backup-001.sqlite3
```

Keep encrypted copies outside the deployment host. Rehearse recovery in an isolated project with a fresh volume and distinct TLS port. On a host where Docker can read the backup file, restore it into the new volume before starting the payment service.

```powershell
$snapshotPath = (Resolve-Path data/backup-001.sqlite3).Path
docker compose -p upi-pilot-restore --env-file data/pilot.env -f compose.pilot.yml run --rm --no-deps --entrypoint python --volume "${snapshotPath}:/restore.sqlite3:ro" upi-monitor /app/operations.py /restore.sqlite3 --backup /app/data/demo.sqlite3
```

Verify the restored ledger, recipient totals, and pending transfers before selecting a cutover point. When the restored service starts, it resumes unfinished simulations and refunds expired reservations. Test restore time and acceptable data loss against your incident recovery targets.

## Before a bank integration

1. Validate decisions in shadow mode with an authorised bank or PSP partner and independently adjudicated data. Agree on approval thresholds, customer verification, fraud reporting, and the process for disputes and reversals.
2. Move the pilot ledger and durable queue to managed infrastructure with tested failover before adding payment workers across hosts. Reconcile each transfer with the upstream provider using a durable idempotency key.
3. Add per-person identity, reviewer MFA, tamper-evident audit retention, encrypted backups, secret rotation, monitoring with an on-call owner, and an independent security review. Scope the regulatory obligations with the partner before testing with live payments or customer data.
4. Qualify OpenBot separately before including it in a bank or public pilot. The LAN deployment uses a pinned 1.2.2 image and a private, authenticated case bridge. Review the pinned image, rehearse PostgreSQL recovery, and test the tenant’s bot and case access through the bank gateway. The HTTPS pilot runs its investigation and bank case view independently. [Backend audit](BACKEND-AUDIT.md)

The pilot currently has one SQLite writer, one local Laya instance, a small fixed set of simulated accounts, and dependencies on hosted reviewers. It provides a test environment for the decision flow and deployment controls.
