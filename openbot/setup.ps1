param([switch]$Start)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$dataPath = Join-Path $project 'data'
$config = Join-Path $dataPath 'openbot.env'

# These helpers also work in Windows PowerShell 5.1, which lacks the newer .NET methods.
function Get-RandomBytes([int]$Count) {
    $bytes = New-Object byte[] $Count
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
    return ,$bytes
}
function Get-RandomHex { [BitConverter]::ToString((Get-RandomBytes 32)).Replace('-', '') }
function Write-Config {
    # Windows PowerShell adds a byte order mark with -Encoding utf8. Docker Compose reads this file.
    param([Parameter(ValueFromPipeline)][string]$Text)
    process { [System.IO.File]::WriteAllText($config, $Text, (New-Object System.Text.UTF8Encoding $false)) }
}
if (-not (Test-Path -LiteralPath $config)) {
    New-Item -ItemType Directory -Path $dataPath -Force | Out-Null
    $template = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'env.example') -Raw
    $encryption = [Convert]::ToBase64String((Get-RandomBytes 32))
    $token = Get-RandomHex
    $bridgeToken = Get-RandomHex
    $template.Replace('KEY_ENCRYPTION_KEY=', "KEY_ENCRYPTION_KEY=$encryption").Replace(
        'UPI_OPENBOT_TOKEN=', "UPI_OPENBOT_TOKEN=$token").Replace(
        'UPI_OPENBOT_BRIDGE_TOKEN=', "UPI_OPENBOT_BRIDGE_TOKEN=$bridgeToken") | Write-Config
} elseif (-not (Select-String -LiteralPath $config -Pattern '^[ \t]*UPI_OPENBOT_BRIDGE_TOKEN[ \t]*=[ \t]*\S+' -Quiet)) {
    $bridgeToken = Get-RandomHex
    $existing = Get-Content -LiteralPath $config -Raw
    if ($existing -match '(?m)^[ \t]*UPI_OPENBOT_BRIDGE_TOKEN[ \t]*=[ \t]*\r?$') {
        $existing -replace '(?m)^[ \t]*UPI_OPENBOT_BRIDGE_TOKEN[ \t]*=[ \t]*\r?$', "UPI_OPENBOT_BRIDGE_TOKEN=$bridgeToken" |
            Write-Config
    } else {
        "$existing`nUPI_OPENBOT_BRIDGE_TOKEN=$bridgeToken`n" | Write-Config
    }
}
if (-not $Start) {
    Write-Output 'Private OpenBot configuration is ready in data/openbot.env.'
    exit 0
}

$settings = @{}
foreach ($line in Get-Content -LiteralPath $config) {
    $parts = $line -split '=', 2
    if ($parts.Count -eq 2) { $settings[$parts[0].Trim()] = $parts[1].Trim().Trim('"', "'") }
}
$required = @('UPI_LLM_API_KEY','UPI_LLM_MODEL','CPK_INTELLIGENCE_API_KEY','KEY_ENCRYPTION_KEY','UPI_OPENBOT_TOKEN','UPI_OPENBOT_BRIDGE_TOKEN')
$missing = @($required | Where-Object { -not $settings[$_] })
if ($missing.Count) { throw "Fill these values in data/openbot.env before starting OpenBot: $($missing -join ', ')." }

# A saved Wi-Fi address stops working when the network changes. Never widen access: fall back to this computer only.
$address = if ($env:UPI_BIND_IP) { $env:UPI_BIND_IP } elseif ($settings['UPI_BIND_IP']) { $settings['UPI_BIND_IP'] } else { '127.0.0.1' }
$local = @([System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() |
    Where-Object { $_.OperationalStatus -eq 'Up' } |
    ForEach-Object { $_.GetIPProperties().UnicastAddresses } | ForEach-Object { $_.Address.ToString() })
if ($local -notcontains $address) {
    Write-Warning "$address is not an address of this computer. Starting on 127.0.0.1. For access on your network, set UPI_BIND_IP in data/openbot.env to your current Wi-Fi address."
    $address = '127.0.0.1'
}
$previousBind = $env:UPI_BIND_IP
$env:UPI_BIND_IP = $address
Push-Location $project
try {
    if (-not (Test-Path -LiteralPath 'node_modules/esbuild')) {
        npm ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    npm run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $python = "$env:USERPROFILE/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe"
    if (-not (Test-Path -LiteralPath $python)) { $python = 'python' }
    & $python -c "from demo_auth import load_demo_passwords; load_demo_passwords('data/demo.signins.json')"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    docker compose --env-file $config -f compose.openbot.yml --profile openbot up --build -d
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $port = if ($settings['UPI_MONITOR_PORT']) { $settings['UPI_MONITOR_PORT'] } else { '8000' }
    Write-Output "Open the workspace at http://${address}:${port}/bank, then choose OpenBot."
} finally {
    $env:UPI_BIND_IP = $previousBind
    Pop-Location
}
