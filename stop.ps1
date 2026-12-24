# Stops the API, the worker and the Studio started by start.ps1. Ollama keeps running (other apps may use it).
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path $root "data\run\pids.json"
if (-not (Test-Path $pidFile)) { Write-Host "Nothing to stop (no data\run\pids.json)."; exit 0 }
$pids = Get-Content $pidFile -Raw | ConvertFrom-Json
foreach ($p in $pids.PSObject.Properties) {
    $proc = Get-Process -Id $p.Value -ErrorAction SilentlyContinue
    if ($proc) {
        # Stop the process and its children (next start spawns a child).
        & taskkill.exe /PID $p.Value /T /F | Out-Null
        Write-Host "Stopped $($p.Name) (pid $($p.Value))"
    }
}
Remove-Item $pidFile -Force
