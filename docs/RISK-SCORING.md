# Reading the simulated risk estimate

**Bank operations → Decision evidence** shows how likely a newly screened payment is to carry a risky label in the simulator. An estimate of 80% applies only to the synthetic scenario mix. It cannot establish the probability of actual UPI fraud.

Laya separately reports confidence in its screening choice. The app stores the advisory estimate and model version alongside the original screening evidence. The estimate has no authority to clear, hold, release or reverse funds. Screening, reviewer inputs and release thresholds are unchanged.

## What changed in version 2

The first model used Laya's confidence and recent spending totals. The new model relies on four measurements available at screening time.

- Payment amount relative to the usual payment to this recipient, falling back to the sender's median.
- Concentration of incoming payments for a first-time recipient, measured as unique senders in 30 minutes divided by unique senders in 24 hours plus four. The extra four dampens small counts.
- Average payment size in the preceding ten minutes.
- Average payment size in that same session if the proposed payment were included.

Both session values are zero when there were no recent payments. Session averages let the model distinguish many small purchases from a few large transfers with the same total. This relationship comes from the simulator's spending patterns. It can give misleading results for other patterns, including many small risky payments.

The [runtime scorer](../risk_scoring.py) uses regularized logistic regression with nonnegative coefficients and a separately fitted sigmoid calibration. The [packaged model](../models/screen-risk.json) includes rounded activity vectors from 191 synthetic training cases without identifiers or labels. Scoring runs locally with the Python standard library and adds no network requests.

## When there is no score

**A missing estimate gives no assurance of safety.** Existing payment checks still apply. Direct credits and immediate safety returns skip Laya. Historical cases retain their original assessments. The scorer withholds a percentage on abstention, inadequate history, incompatible model data or an amount outside the training range of ₹49.71 to ₹2,462.98.

Within that range, at least five training cases must have similar payment activity. The check uses standardized Euclidean distance across the transformed amount ratio, incoming concentration, recent average and log payment count. The radius is the 97.5th percentile of distances to the fifth nearest other case in the fitting set. This is a heuristic for unfamiliar activity. It cannot detect every change in payment patterns.

## Model comparison

Replaying 540 archived synthetic cases under the current admission policy left 319 for screening. The remaining 221 were direct credits or safety stops. The trainer stratified by scenario, grouped identical feature vectors and used 191 cases for fitting, 64 for calibration and 64 for comparison. Features exclude scenario names, labels, outcomes, reviewer votes and identifiers. The 64 comparison cases were reused during development and informed model selection. They are a benchmark, with no claim of independent validation.

| Score on the same 64 cases | Brier score | Log loss |
| --- | ---: | ---: |
| Raw Laya hold confidence as a proxy | 0.15794 | 0.48490 |
| Calibrated Laya confidence alone | 0.13712 | 0.43146 |
| Previous risk model | 0.02796 | 0.13211 |
| New activity features plus Laya confidence | 0.01669 | 0.10439 |
| **Packaged activity model** | **0.01474** | **0.09779** |

Lower is better on both measures. Brier score averages squared probability errors. Log loss penalizes confident mistakes more strongly. All 64 cases received an estimate. Mean estimated risk was 57.33% against 36 risky labels out of 64 (56.25%). This deliberately high prevalence limits transfer to other populations.

In a five-fold check on the 255 development cases, each round used three folds for fitting, one for calibration and one for evaluation. The activity model narrowly led the combined model on Brier score (0.01849 vs 0.01894) and log loss (0.10992 vs 0.11302). The difference is small. Keeping Laya's confidence separate also avoids making the percentage depend on changes in its prompts. Comparisons involving Laya use archived predictions.

## Stress tests

A new batch of 540 simulated payments used seed 98231, excluding archived transaction amounts. It follows the same scenario generator. Of the 312 admitted for screening, 177 had risky labels. Before filtering, version 2 scored 0.01764 on Brier score and 0.10435 on log loss. It displayed 309 estimates, with Brier score 0.01781 and log loss 0.10522. **All three withheld cases had risky labels.** The trainer also reports a diagnostic for the previous model with Laya's input fixed at 50%. That comparison cannot measure how the previous system would perform with live Laya predictions.

The trainer also refits eight times, omitting one scenario family each time. Without examples of concentrated incoming payments, the refitted model assigned the 59 risky cases in that family just 3.3% risk on average. Without ordinary busy sessions, it assigned the 19 ordinary cases 47.3% on average. The similarity check withheld all percentages in both experiments. Other patterns still caused errors. When steady recipient traffic was omitted, eight of nine routine cases received estimates averaging 24.9%. Independent, time-separated evaluation would be needed before considering automated use.

## Live screening checks

The [live test](../tests/live_risk.py) exercised the pinned local Laya service and `synthetic-risk-v2-c15e575e6c67` with 540 generated payments (seed 781923). It used one disposable SQLite ledger per case and normal admission rules. Each payment was submitted twice with the same request key. The test checked the original reference, receiver receipt, journal balance and remaining reservations. It recorded holds before cancelling them for cleanup. The hosted review panel did not participate. These results describe screening only.

| Synthetic label | Credited | Held | Stopped by sender report | Total |
| --- | ---: | ---: | ---: | ---: |
| Ordinary | 295 | 5 | 0 | 300 |
| Risky | 5 | 175 | 60 | 240 |

Of 313 live screenings, 310 displayed a score. The similarity check withheld three estimates, one risky and two ordinary. On the 310 displayed scores, Brier score was 0.01655 and log loss was 0.10001. Direct credits (167) and sender safety stops (60) skipped Laya and the scorer. All 540 ledgers balanced after cleanup.

**Where the system missed cases**

- Three split-payment examples were credited with advisory estimates of 90.3%, 94.7% and 95.6%. A high estimate alone cannot trigger a hold.
- Two small payments to recipients with concentrated incoming traffic posted directly. The recipients were below the admission rule's concentration cutoff, so neither payment received a score.
- The five ordinary holds included three quiet first payments, one familiar purchase and one recipient with steady incoming traffic. They illustrate the extra review work that a screening hold can create.

The four risky credits from the earlier archived replay also settled when repeated against the live checkpoint. Three were split payments and one was a direct credit. They are separate from the 540-case table above.

The 16 separate boundary cases covered direct credit versus screening, absent and sparse history, safety reports, large first payments, rapid activity, recipient concentration and amounts one paise to either side of each training limit. Unit tests also confirmed that a delayed settlement remains visible until it enters history, and that a payment at the exact ten-minute boundary appears only once.

These labels come from the same simulator used for development. A hold may still be released after review. This test cannot establish real-world fraud recall or prevented losses.

## Reproduce locally

With Docker Desktop running, the project's local Laya container healthy and the Python 3.12 slim image cached, run the following from the project root. The runner mounts only the required source files and synthetic model read-only. Use `-PerCohort 0` for boundary cases alone. The optional `-Recheck` repeats four earlier misses separately.

```powershell
.\tests\run-live-risk.ps1 -PerCohort 60 -Recheck
```

From the project root, use Python with NumPy for fitting. The ignored file `data/holdout-540-results.json` is required to reproduce the archived benchmark. The packaged scorer runs without the archive.

```powershell
python tests/train_risk.py --stress
python -m unittest discover -s tests -q
```

The trainer prints metrics without writing files by default. Adding `--export` replaces the packaged model. Restart the application after replacing it because the process caches the file.
