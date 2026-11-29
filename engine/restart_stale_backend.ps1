param(
    [Parameter(Mandatory = $true)][string]$Root,
    [Parameter(Mandatory = $true)][string]$PythonExe
)

$ErrorActionPreference = "Stop"

$connections = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)
$processIds = @($connections | Select-Object -ExpandProperty OwningProcess -Unique)
if ($processIds.Count -ne 1) { exit 0 }

$backend = Get-CimInstance Win32_Process -Filter "ProcessId = $($processIds[0])" -ErrorAction SilentlyContinue
if (-not $backend -or -not $backend.ExecutablePath -or -not $backend.CommandLine) { exit 0 }
if ($backend.CommandLine -notmatch '(?i)engine\.main:app') { exit 0 }

$health = $null
try { $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2 } catch { }
if (-not $health -or ($health.model -notlike "*parakeet*" -and $health.model -notlike "*whisper*")) { exit 0 }

$appDirMatch = [regex]::Match($backend.CommandLine, '--app-dir(?:=|\s+)(?:"([^"]+)"|''([^'']+)''|(\S+))')
$differentProject = [System.IO.Path]::GetFullPath($backend.ExecutablePath) -ine [System.IO.Path]::GetFullPath($PythonExe)
if ($appDirMatch.Success) {
    $runningRoot = $appDirMatch.Groups[1].Value
    if (-not $runningRoot) { $runningRoot = $appDirMatch.Groups[2].Value }
    if (-not $runningRoot) { $runningRoot = $appDirMatch.Groups[3].Value }
    $differentProject = $differentProject -or ([System.IO.Path]::GetFullPath($runningRoot) -ine [System.IO.Path]::GetFullPath($Root))
}

$engineRoot = Join-Path $Root "engine"
$latestSource = Get-ChildItem -LiteralPath $engineRoot -Filter "*.py" -File -Recurse |
    Where-Object { $_.FullName -notmatch '[\\/]\.venv[\\/]' } |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
if (-not $latestSource) { exit 0 }

$startedAt = [datetime]$backend.CreationDate
if (-not $differentProject -and $latestSource.LastWriteTime -le $startedAt) { exit 0 }

Write-Host "Replacing the verified P.E.K.K.A. backend on port 8000 with Offline-Voice-Agent's backend..."
Stop-Process -Id $backend.ProcessId -Force
$deadline = [DateTime]::UtcNow.AddSeconds(20)
do {
    Start-Sleep -Milliseconds 250
    $remaining = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)
} while ($remaining.Count -gt 0 -and [DateTime]::UtcNow -lt $deadline)

if ($remaining.Count -gt 0) {
    throw "The stale P.E.K.K.A. backend did not release port 8000. Close it manually, then launch again."
}
