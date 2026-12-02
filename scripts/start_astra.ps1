# Starts ASTRA (frontend, backend and database) and opens it in the browser. Saved missions are kept.
#   -Rebuild     build the app again after changing its code
#   -NoBrowser   don't open the browser
param([switch]$Rebuild, [switch]$NoBrowser)
$root = Split-Path $PSScriptRoot -Parent
$compose = @('compose', '-f', (Join-Path $root 'docker-compose.yml'), '-f', (Join-Path $root 'docker-compose.local.yml'))

function Test-Docker {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'SilentlyContinue'
    docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
    $ok = $LASTEXITCODE -eq 0
    $ErrorActionPreference = $old
    return $ok
}

function Stop-WithMessage([string]$Text) { Write-Host "`nASTRA didn't start: $Text" -ForegroundColor Red; exit 1 }

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Stop-WithMessage 'Docker is not installed. Install Docker Desktop, then try again.'
}
if (-not (Test-Docker)) {
    Write-Host 'Starting Docker Desktop. This can take a few minutes...'
    $bin = Split-Path (Get-Command docker).Source -Parent
    $app = @((Join-Path $bin '..\..\Docker Desktop.exe'), "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe",
             "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $app) { Stop-WithMessage 'Docker Desktop was not found. Open it yourself, wait until it is running, then try again.' }
    Start-Process -FilePath (Resolve-Path $app).Path
    $end = (Get-Date).AddMinutes(4)
    while (-not (Test-Docker)) {
        if ((Get-Date) -gt $end) { Stop-WithMessage 'Docker did not start in time. Check Docker Desktop for an error, then try again.' }
        Start-Sleep -Seconds 3
    }
}

foreach ($port in 5173, 8000) {
    $other = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
        ForEach-Object { Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue } |
        Where-Object { $_.ProcessName -notmatch 'docker|wslrelay|vpnkit' } | Select-Object -First 1
    if ($other) {
        Stop-WithMessage "port $port is being used by $($other.ProcessName). If it is ASTRA's old developer window (npm run dev), close it and try again."
    }
}

Write-Host 'Starting ASTRA. The first start needs the internet and can take 10-20 minutes...'
$options = @('up', '-d', 'db', 'api', 'web')
if ($Rebuild) { $options = @('up', '-d', '--build', 'db', 'api', 'web') }
docker @compose @options
if ($LASTEXITCODE -ne 0) { Stop-WithMessage 'Docker could not start it. The error is shown above.' }

$end = (Get-Date).AddMinutes(3)
$ready = $false
while (-not $ready -and (Get-Date) -lt $end) {
    try {
        $presets = Invoke-RestMethod 'http://127.0.0.1:8000/api/presets' -TimeoutSec 5
        $page = Invoke-WebRequest 'http://127.0.0.1:5173/' -UseBasicParsing -TimeoutSec 5
        $ready = [bool]($presets | Where-Object { $_.id -eq 'vikram' }) -and $page.StatusCode -eq 200
    } catch { }
    if (-not $ready) { Start-Sleep -Seconds 2 }
}
if (-not $ready) { Stop-WithMessage 'it started but is not responding. Check the containers in Docker Desktop, then try again.' }
Write-Host "`nASTRA is ready: http://127.0.0.1:5173" -ForegroundColor Green
Write-Host 'Keep Docker Desktop open while you use it.'
if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:5173/app/landing' }
exit 0
