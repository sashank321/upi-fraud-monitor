# Backend audit · 29 November 2026

This historical audit predates [screened retries, standalone safety reports and early returns](PAYMENT-FLOW.md). The confirmed retry shortcut described below has been removed.

## Patches

| Finding | Control |
| --- | --- |
| A new safety report could arrive after a payment’s evidence snapshot. | Check for a report inside the SQLite transaction that posts receiver credit. The check also applies after the cancellation window. Record an auditable return if a report applies. |
| The private OpenBot listener relied on its network location for access control. | Require a separate bearer token at the listener. Restrict the agent gateway to an internal Docker network with no published ports. Keep the bank session check at OpenBot’s browser gateway. |
| Reviewers could recommend release based on other reviewers’ opinions, sparse evidence, or an assumed explanation. | Start the parallel specialists from the same facts. Validate the exact tool call, decision and cited evidence categories. Require recorded evidence to account for every material warning. Laya receives typed votes and evidence categories. |
| The payment and Laya images had Debian updates available. | Upgrade installed packages at build and verify the OpenSSL and account-tool package versions. Bound hosted model responses and validate request framing on the private Laya endpoint. |

The workspace npm scan and OSV checks for Laya’s installed Python packages returned no findings. The Debian OSV inventory went from 93 to 91 advisory matches per Python image after updates. These are package-level matches. Track unfixed advisories and assess whether their affected features are reachable in the deployed image. [OSV](https://osv.dev/)

## Hosted review probe

Six configured NVIDIA roles each received three invented cases. The probe calls the primary model directly with the same tool schema as the app. It sends no live ledger records, skips fallback, and tests each role in isolation. The first prompt revision produced 18 valid responses. The stricter revision produced 16 valid responses and two coordinator transport errors.

| Synthetic case | First revision | Stricter revision |
| --- | --- | --- |
| Usual ₹485 purchase | 6 settle | 5 settle, 1 transport error |
| ₹45,000 to a recipient with a typical ₹485 payment | 3 settle, 2 uncertain, 1 reverse | 3 uncertain, 2 reverse, 1 transport error |
| Customer reports being asked to pay to receive money | 1 reverse, 5 uncertain after validation | 5 reverse, 1 uncertain after validation |

All 65 regression tests passed in the rebuilt Linux image. The isolated stack credited a ₹47.60 payment through the low-value route, cleared an ordinary ₹485 payment through Laya, and returned a ₹45,000 outlier after six reviews. The balance reconciled, and OpenBot streamed the reversal to a signed-in bank session. These checks verify decision paths and API compatibility. Fraud recall and false-hold rates need a larger independent dataset.

Run the same synthetic probe from the project root with the active Python runtime.

```powershell
$env:PYTHONPATH = '.'
python tests/evaluate_reviewers.py --config data/openbot.env --output data/reviewer-probe.json
```

## Free API candidates

- **Groq GPT-OSS 120B** is the first challenger for the coordinator. Its free tier currently lists 30 requests per minute, 1,000 per day, and limits by token volume. Tool calling fits the current advisory schema. A separate Groq key is required for a comparison. [Tool calling](https://console.groq.com/docs/tool-use/local-tool-calling), [rate limits](https://console.groq.com/docs/rate-limits)
- **Gemini 3.1 Flash-Lite** is a lightweight challenger for the case brief. Google offers free input and output and may use free-tier requests to improve its products. Use invented fixtures for that tier. [Gemini API pricing](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)
- The existing NVIDIA credential returned HTTP 410 for GPT-OSS 120B, GPT-OSS 20B, and Gemma 4 31B. The configured review models remain in service. Select any replacement using schema-validity rate, unsafe release rate, false holds, p95 latency, and provider availability.

## Remaining demo shortcuts

- Transfers below ₹250 bypass the model. The rolling aggregate, sender controls and safety reports still apply. The confirmed retry in the LAN demo can also post without running the model again. The HTTPS pilot disables that retry path.
- OpenBot uses a shared demo identity. A bank deployment needs individual reviewer access, MFA, separately scoped recovery controls, and audit retention.
- The evidence consists of simulator history and customer reports. Device trust, independently verified payment intent, and bank or PSP fraud signals require a partner integration. Agent agreement cannot supply those missing facts.
- Multiple model IDs and credentials still share a provider. An outage or quota exhaustion can cause unnecessary returns. Rotate the credentials previously pasted into chat and keep replacements in private configuration.
