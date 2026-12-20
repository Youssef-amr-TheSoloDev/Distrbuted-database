# ==============================================================================
# Distributed Banking Transfer System - Stress Test Script
# Course: Distributed Database Systems (Fall 2026)
#
# Automates: start containers -> run load tester -> stop roach2 -> restart roach2
# Prerequisites: Docker Desktop, Python 3.11+, httpx
# Run from: project root directory
# ==============================================================================

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$ProjectRoot = Resolve-Path .
$LoadTesterLog = Join-Path $ProjectRoot "load-test-output.txt"
$LoadTesterErr = Join-Path $ProjectRoot "load-test-error.txt"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Distributed Banking System - Automated Stress Test" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

# Step 1: Start Docker containers
Write-Host "[1/6] Starting Docker containers..." -ForegroundColor Yellow
docker compose up -d
if ($LASTEXITCODE -ne 0) {
    Write-Error "Failed to start Docker containers. Aborting."
    exit 1
}
Write-Host "  Containers started." -ForegroundColor Green
Write-Host ""

# Step 2: Wait for services to be healthy
Write-Host "[2/6] Waiting for services to become healthy..." -ForegroundColor Yellow
$maxRetries = 30
$retryCount = 0
$apiReady = $false

while ($retryCount -lt $maxRetries) {
    try {
        $resp = Invoke-WebRequest -Uri "http://localhost:8000/health" -TimeoutSec 3 -UseBasicParsing
        if ($resp.StatusCode -eq 200) {
            $apiReady = $true
            break
        }
    } catch {
        # API not ready yet
    }
    $retryCount++
    Start-Sleep -Seconds 2
}

if (-not $apiReady) {
    Write-Error "API did not become healthy. Aborting."
    exit 1
}

Write-Host "  API is healthy." -ForegroundColor Green
Write-Host ""

# Step 3: Start the load tester in the background
Write-Host "[3/6] Starting custom Python load tester (background)..." -ForegroundColor Yellow

$loadTesterProc = Start-Process -FilePath "python" `
    -ArgumentList @("load-tester\load_test.py", "--url", "http://localhost:8000/transfers", "--concurrency", "500", "--requests", "500") `
    -RedirectStandardOutput $LoadTesterLog `
    -RedirectStandardError $LoadTesterErr `
    -PassThru `
    -WorkingDirectory $ProjectRoot

Write-Host "  Load tester started (PID: $($loadTesterProc.Id))." -ForegroundColor Green
Write-Host ""

# Step 4: Wait 10 seconds, then stop roach2
Write-Host "[4/6] Waiting 10 seconds before node failure..." -ForegroundColor Yellow
Start-Sleep -Seconds 10

Write-Host "  Simulating node failure: docker compose stop roach2" -ForegroundColor Red
docker compose stop roach2
if ($LASTEXITCODE -ne 0) {
    Write-Warning "Failed to stop roach2. Continuing anyway."
}
Write-Host "  roach2 stopped." -ForegroundColor Red
Write-Host ""

# Step 5: Wait 15 seconds with roach2 down
Write-Host "[5/6] Waiting 15 seconds with roach2 down..." -ForegroundColor Yellow
Start-Sleep -Seconds 15

Write-Host "  Restarting roach2: docker compose start roach2" -ForegroundColor Green
docker compose start roach2
if ($LASTEXITCODE -ne 0) {
    Write-Warning "Failed to start roach2. Continuing anyway."
}
Write-Host "  roach2 restarted." -ForegroundColor Green
Write-Host ""

# Step 6: Wait for load tester to finish
Write-Host "[6/6] Waiting for load tester to complete..." -ForegroundColor Yellow

$waitResult = Wait-Process -Id $loadTesterProc.Id -Timeout 120 -ErrorAction SilentlyContinue
if (-not $waitResult) {
    Write-Warning "Load tester did not exit within 120 seconds. Terminating..."
    Stop-Process -Id $loadTesterProc.Id -Force -ErrorAction SilentlyContinue
}

Write-Host "  Load tester finished." -ForegroundColor Green
Write-Host ""

# Step 7: Print final logs
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  LOAD TESTER OUTPUT" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
if (Test-Path $LoadTesterLog) {
    Get-Content $LoadTesterLog
} else {
    Write-Host "  (no output file found)"
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  LOAD TESTER ERRORS" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
if (Test-Path $LoadTesterErr) {
    Get-Content $LoadTesterErr
} else {
    Write-Host "  (no error file found)"
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  DOCKER COMPOSE LOGS (last 50 lines)" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
docker compose logs --tail=50

Write-Host ""
Write-Host "Stress test complete." -ForegroundColor Green