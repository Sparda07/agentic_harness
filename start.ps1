# Starts the content harness on this laptop: Ollama (if needed), the API, the worker and the Studio.
# Everything listens on 127.0.0.1 only. Logs go to data\logs, process ids to data\run\pids.json.
# Usage:  double-click the "AI Content Studio" desktop icon (made by install-shortcut.ps1), or
#         powershell -ExecutionPolicy Bypass -File .\start.ps1        (add -NoBrowser to skip opening the Studio)
#         powershell -ExecutionPolicy Bypass -File .\stop.ps1
# Safe to run again: if everything already runs it only opens the Studio.
param([switch]$NoBrowser, [switch]$Rebuild)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root "backend"
$studio = Join-Path $root "studio"
$python = Join-Path $backend ".venv\Scripts\python.exe"
$logs = Join-Path $root "data\logs"
$run = Join-Path $root "data\run"
New-Item -ItemType Directory -Force $logs, $run | Out-Null

function Test-Url([string]$url) {
    try { Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
}

function Wait-Url([string]$url, [int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Url $url) { return $true }
        Start-Sleep -Milliseconds 700
    }
    return $false
}

if (-not (Test-Path $python)) { throw "Python environment not found at $python. See README.md, section 'First-time setup'." }

$pidFile = Join-Path $run "pids.json"
if (Test-Path $pidFile) {
    $old = Get-Content $pidFile -Raw | ConvertFrom-Json
    $names = @($old.PSObject.Properties)
    $alive = @($names | Where-Object { Get-Process -Id $_.Value -ErrorAction SilentlyContinue })
    if ($alive.Count -eq $names.Count -and (Test-Url "http://127.0.0.1:3000") -and (Test-Url "http://127.0.0.1:8000/system/health")) {
        Write-Host "Already running." -ForegroundColor Green
        if (-not $NoBrowser) { Start-Process "http://127.0.0.1:3000" }
        exit 0
    }
    # Half running (one part crashed): stop the parts this script started, then start everything again.
    foreach ($p in $alive) { & taskkill.exe /PID $p.Value /T /F | Out-Null }
    Remove-Item $pidFile -Force
}

# 1. Ollama (the local planner model)
if (-not (Test-Url "http://127.0.0.1:11434/api/tags")) {
    $ollama = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $ollama) {
        Write-Host "Starting Ollama ..."
        Start-Process -FilePath $ollama -ArgumentList "serve" -WindowStyle Hidden | Out-Null
        if (-not (Wait-Url "http://127.0.0.1:11434/api/tags" 30)) { Write-Host "Ollama did not start. Jobs will wait until it runs." -ForegroundColor Yellow }
    } else {
        Write-Host "Ollama is not installed. Jobs will wait for it (or use the manual plan form)." -ForegroundColor Yellow
    }
}

# 2. Studio build (first run, after the Studio's code changed, or with -Rebuild)
$buildId = Join-Path $studio ".next\BUILD_ID"
$stale = $false
if (Test-Path $buildId) {
    $built = (Get-Item $buildId).LastWriteTime
    $newest = Get-ChildItem -Recurse -File (Join-Path $studio "app"), (Join-Path $studio "components"), (Join-Path $studio "lib") |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    $stale = $newest -and $newest.LastWriteTime -gt $built
}
if ($Rebuild -or $stale -or -not (Test-Path $buildId)) {
    Write-Host "Building the Studio (first run takes a minute) ..."
    Push-Location $studio
    try { npm run build | Out-Host; if ($LASTEXITCODE -ne 0) { throw "Studio build failed" } } finally { Pop-Location }
}

# 3. API, worker and Studio
$api = Start-Process -FilePath $python -ArgumentList "-u", "-m", "uvicorn", "harness.api.app:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $backend -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $logs "api.out.log") -RedirectStandardError (Join-Path $logs "api.log")
if (-not (Wait-Url "http://127.0.0.1:8000/system/health" 40)) { throw "The API did not start. See data\logs\api.log" }

$worker = Start-Process -FilePath $python -ArgumentList "-u", "-m", "harness.worker" -WorkingDirectory $backend -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $logs "worker.out.log") -RedirectStandardError (Join-Path $logs "worker.log")
Start-Sleep -Seconds 2
if ($worker.HasExited) { throw "The worker stopped at once. See data\logs\worker.log" }

$node = (Get-Command node).Source
$nextBin = Join-Path $studio "node_modules\next\dist\bin\next"
$studioProc = Start-Process -FilePath $node -ArgumentList "`"$nextBin`"", "start", "-H", "127.0.0.1", "-p", "3000" `
    -WorkingDirectory $studio -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $logs "studio.out.log") -RedirectStandardError (Join-Path $logs "studio.log")
if (-not (Wait-Url "http://127.0.0.1:3000" 40)) { throw "The Studio did not start. See data\logs\studio.log" }

@{ api = $api.Id; worker = $worker.Id; studio = $studioProc.Id } | ConvertTo-Json | Set-Content -Encoding utf8 $pidFile

Write-Host ""
Write-Host "Running:" -ForegroundColor Green
Write-Host "  Studio   http://127.0.0.1:3000"
Write-Host "  API      http://127.0.0.1:8000/docs"
Write-Host "  Logs     $logs"
Write-Host "  Stop     .\stop.ps1"
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:3000" }
