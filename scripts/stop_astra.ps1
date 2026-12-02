# Stops ASTRA. It never deletes saved missions, landers or models.
#   -Force   don't ask, even if a mission, report card or training run is in progress
param([switch]$Force)
$root = Split-Path $PSScriptRoot -Parent
$compose = @('compose', '-f', (Join-Path $root 'docker-compose.yml'), '-f', (Join-Path $root 'docker-compose.local.yml'))

function Test-Docker {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'SilentlyContinue'
    docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
    $ok = $LASTEXITCODE -eq 0
    $ErrorActionPreference = $old
    return $ok
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue) -or -not (Test-Docker)) {
    Write-Host 'Docker is not running, so ASTRA is already stopped.'
    exit 0
}
$busy = @()
foreach ($m in 'touchdown', 'rover', 'moon') {
    try { if ((Invoke-RestMethod "http://127.0.0.1:8000/api/$m/telemetry" -TimeoutSec 5).status -in 'running', 'paused') { $busy += "$m mission" } } catch { }
}
try { if ((Invoke-RestMethod 'http://127.0.0.1:8000/api/touchdown/training' -TimeoutSec 5).runs | Where-Object { $_.process_alive }) { $busy += 'AI training' } } catch { }
try {
    foreach ($p in (Invoke-RestMethod 'http://127.0.0.1:8000/api/presets?module=touchdown' -TimeoutSec 5)) {
        $card = Invoke-RestMethod "http://127.0.0.1:8000/api/report-card/latest?preset=$($p.id)" -TimeoutSec 5
        if ($card.status -in 'starting', 'running') { $busy += 'report card' }
    }
} catch { }
if ($busy -and -not $Force) {
    Write-Host "In progress: $(($busy | Select-Object -Unique) -join ', '). Stopping ASTRA will end it." -ForegroundColor Yellow
    if ((Read-Host 'Type YES to stop anyway') -ne 'YES') { Write-Host 'ASTRA is still running.'; exit 2 }
}
docker @compose stop web api db
if ($LASTEXITCODE -ne 0) { Write-Host 'ASTRA could not be stopped. The error is shown above.' -ForegroundColor Red; exit 1 }
Write-Host 'ASTRA has stopped. Your saved data has been kept.' -ForegroundColor Green
exit 0
