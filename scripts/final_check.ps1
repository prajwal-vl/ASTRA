# Final ASTRA checks: frontend, full test suite and running app. Run from any folder:
#   powershell -ExecutionPolicy Bypass -File scripts\final_check.ps1
# Add -SkipFullTests for a quick check only. A quick check is not a final pass.
# The full tests use a temporary, empty database. This script never uses ASTRA's real database or changes a mission.
param([switch]$SkipFullTests)

$root = Split-Path $PSScriptRoot -Parent
$failed = New-Object System.Collections.ArrayList
$image = 'astra-local-api:latest'
$db = "astra-check-db-$PID"
$build = Join-Path ([IO.Path]::GetTempPath()) "astra-check-build-$PID"

function Invoke-Check([string]$Name, [scriptblock]$Job) {
    Write-Host "`n== $Name"
    try {
        $global:LASTEXITCODE = 0
        & $Job
        if ($LASTEXITCODE -ne 0) { throw "exit code $LASTEXITCODE" }
        Write-Host "PASS: $Name" -ForegroundColor Green
    } catch {
        Write-Host "FAIL: $Name ($($_.Exception.Message))" -ForegroundColor Red
        [void]$failed.Add($Name)
    }
}

Push-Location (Join-Path $root 'frontend')
try {
    Invoke-Check 'Frontend types' { npx.cmd --no-install tsc --noEmit }
    Invoke-Check 'Frontend build' { npx.cmd --no-install vite build --outDir $build --emptyOutDir --logLevel error }
} finally { Pop-Location }

Invoke-Check 'Backend is running' {
    $presets = Invoke-RestMethod 'http://127.0.0.1:8000/api/presets' -TimeoutSec 10
    if (-not ($presets | Where-Object { $_.id -eq 'vikram' })) { throw 'the Vikram preset is missing' }
}
Invoke-Check 'Frontend is running' {
    $page = Invoke-WebRequest 'http://127.0.0.1:5173/' -UseBasicParsing -TimeoutSec 10
    if ($page.StatusCode -ne 200) { throw "HTTP $($page.StatusCode)" }
}

if ($SkipFullTests) {
    Write-Host "`nSKIPPED: full test suite" -ForegroundColor Yellow
} else {
    Invoke-Check 'Full test suite (temporary database, about 10-15 minutes)' {
        docker run -d --rm --name $db --tmpfs /var/lib/postgresql/data -e POSTGRES_USER=astra -e POSTGRES_PASSWORD=astra -e POSTGRES_DB=astra postgres:16 | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'the temporary database could not start' }
        try {
            docker run --rm --network "container:$db" -v "${root}:/src:ro" -w /src -e PYTHONPATH=/src -e PYTHONDONTWRITEBYTECODE=1 -e ASTRA_TEMP_DB=yes -e ASTRA_DATA_DIR=/tmp/data -e ASTRA_CHECKPOINT_DIR=/tmp/checkpoints $image sh /src/scripts/run_full_tests.sh
            $testCode = $LASTEXITCODE
        } finally {
            docker stop $db | Out-Null        # this run's temporary database only
        }
        $global:LASTEXITCODE = $testCode
    }
}

Write-Host ''
if ($failed.Count) {
    Write-Host "NOT READY. Failed: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
if ($SkipFullTests) {
    Write-Host 'Quick checks passed. Run without -SkipFullTests before the final demo.' -ForegroundColor Yellow
    exit 2
}
Write-Host 'All automatic checks passed. Now rehearse the demo in the app.' -ForegroundColor Green
exit 0
