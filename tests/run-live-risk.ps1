# Use the existing checkpoint's private network. Only code and the synthetic model
# are mounted, with no write access to the workspace or access to the demo ledger.
param(
    [ValidateRange(0,60)][int]$PerCohort = 5,
    [switch]$Recheck,
    [string]$LayaContainer = "upi-fraud-openbot-laya-1"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$files = @(
    "autonomous_store.py", "hosted_agent.py", "investigation.py", "laya_decisions.py",
    "operations.py", "orchestration.py", "payments.py", "risk_scoring.py", "specialists.py",
    "models/screen-risk.json", "tests/benchmark_holdout.py", "tests/benchmark_payments.py",
    "tests/replay_decisions.py", "tests/live_risk.py"
)
$mounts = foreach ($file in $files) {
    "--mount"
    "type=bind,source=$(Join-Path $root $file),target=/app/$file,readonly"
}
$options = @("--per-cohort", $PerCohort)
if ($Recheck) { $options += "--recheck" }
docker run --rm --pull never --network "container:$LayaContainer" --read-only --tmpfs /tmp `
    -w /app -e PYTHONPATH=/app:/app/tests @mounts python:3.12-slim python -Bu tests/live_risk.py @options
if ($LASTEXITCODE -ne 0) { throw "Live risk checks failed with exit code $LASTEXITCODE." }
