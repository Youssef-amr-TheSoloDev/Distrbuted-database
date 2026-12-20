@echo off
:: ================================================================================
:: Distributed Banking Transfer System - CMD Test Script
:: Course: Distributed Database Systems (Fall 2026)
::
:: Tests the banking system using cURL commands and collects results.
:: Run from the project root directory in Windows Command Prompt (cmd.exe).
:: Prerequisites: Docker Desktop, curl, Python 3.11+ with httpx
:: ================================================================================

setlocal enabledelayedexpansion

set PROJECT_ROOT=%~dp0..
set RESULTS_DIR=%PROJECT_ROOT%\test-results
set TIMESTAMP=%DATE:~10,4%%DATE:~4,2%%DATE:~7,2%_%TIME:~0,2%%TIME:~3,2%%TIME:~6,2%
set TIMESTAMP=%TIMESTAMP: =0%

if not exist "%RESULTS_DIR%" mkdir "%RESULTS_DIR%"

set LOG_FILE=%RESULTS_DIR%\test-run-%TIMESTAMP%.log
set TRANSFER_LOG=%RESULTS_DIR%\transfers-%TIMESTAMP%.txt

echo ================================================================ > %LOG_FILE%
echo Distributed Banking System - CMD Test Run >> %LOG_FILE%
echo Date/Time: %DATE% %TIME% >> %LOG_FILE%
echo ================================================================ >> %LOG_FILE%

echo [1/6] Starting Docker containers... >> %LOG_FILE%
docker compose up -d >> %LOG_FILE% 2>&1
if %ERRORLEVEL% neq 0 (
    echo ERROR: Failed to start Docker containers. >> %LOG_FILE%
    exit /b 1
)
echo   Containers started. >> %LOG_FILE%

echo [2/6] Waiting for API to become healthy... >> %LOG_FILE%
set /a retry=0
set /a maxRetries=30
set apiReady=0

:healthLoop
if !retry! geq %maxRetries% goto healthTimeout
curl -s -o nul -w "%{http_code}" http://localhost:8000/health --max-time 3 > %RESULTS_DIR%\healthcode.tmp 2>nul
set /p code=<%RESULTS_DIR%\healthcode.tmp
if "!code!"=="200" (
    set apiReady=1
    goto healthReady
)
set /a retry+=1
timeout /t 2 /nobreak >nul
goto healthLoop

:healthTimeout
echo ERROR: API did not become healthy. >> %LOG_FILE%
exit /b 1

:healthReady
echo   API is healthy (HTTP 200). >> %LOG_FILE%
curl -s http://localhost:8000/health >> %LOG_FILE% 2>&1
echo. >> %LOG_FILE%

echo [3/6] Creating seed accounts... >> %LOG_FILE%
set /a accountCount=0

for /L %%i in (0,1,9) do (
    echo Creating seed account %%i... >> %LOG_FILE%
    curl -s -X POST "http://localhost:8000/accounts" ^
        -H "Content-Type: application/json" ^
        -d "{\"owner_name\":\"Seed User %%i\",\"initial_balance\":\"10000.00\"}" ^
        >> %TRANSFER_LOG% 2>&1
    if %ERRORLEVEL% equ 0 (
        set /a accountCount+=1
    )
)

echo   Created %accountCount% seed accounts. >> %LOG_FILE%

echo [4/6] Running idempotency test... >> %LOG_FILE%

for /f "tokens=*" %%k in ('powershell -command "[guid]::NewGuid().ToString()"') do set IDEM_KEY=%%k

echo   Idempotency key: %IDEM_KEY% >> %LOG_FILE%

curl -s -X POST "http://localhost:8000/transfers" ^
    -H "Content-Type: application/json" ^
    -d "{\"from_id\":\"00000000-0000-0000-0000-000000000001\",\"to_id\":\"00000000-0000-0000-0000-000000000002\",\"amount\":\"50.00\",\"idempotency_key\":\"%IDEM_KEY%\"}" ^
    >> %TRANSFER_LOG% 2>&1

curl -s -X POST "http://localhost:8000/transfers" ^
    -H "Content-Type: application/json" ^
    -d "{\"from_id\":\"00000000-0000-0000-0000-000000000001\",\"to_id\":\"00000000-0000-0000-0000-000000000002\",\"amount\":\"50.00\",\"idempotency_key\":\"%IDEM_KEY%\"}" ^
    >> %TRANSFER_LOG% 2>&1

echo   Idempotency test completed (see transfers log). >> %LOG_FILE%

echo [5/6] Running concurrent load test... >> %LOG_FILE%
python load-tester\load_test.py --url http://localhost:8000/transfers --concurrency 500 --requests 500 >> %LOG_FILE% 2>&1
if %ERRORLEVEL% neq 0 (
    echo WARNING: Load tester exited with code %ERRORLEVEL%. >> %LOG_FILE%
)
echo   Load test completed. >> %LOG_FILE%

echo [6/6] Simulating node failure (stop roach2)... >> %LOG_FILE%
docker compose stop roach2 >> %LOG_FILE% 2>&1
echo   roach2 stopped. Waiting 15 seconds... >> %LOG_FILE%
timeout /t 15 /nobreak >nul

echo Restarting roach2... >> %LOG_FILE%
docker compose start roach2 >> %LOG_FILE% 2>&1
echo   roach2 restarted. >> %LOG_FILE%

echo. >> %LOG_FILE%
echo ================================================================ >> %LOG_FILE%
echo FINAL STATE COLLECTION >> %LOG_FILE%
echo ================================================================ >> %LOG_FILE%

echo Container status: >> %LOG_FILE%
docker compose ps >> %LOG_FILE% 2>&1

echo. >> %LOG_FILE%
echo HAProxy stats: >> %LOG_FILE%
curl -s http://localhost:8080/ >> %LOG_FILE% 2>&1

echo. >> %LOG_FILE%
echo CockroachDB node health: >> %LOG_FILE%
curl -s http://localhost:8081/_status/vars >> %LOG_FILE% 2>&1

echo. >> %LOG_FILE%
echo Test completed at %DATE% %TIME% >> %LOG_FILE%
echo Results saved to: %LOG_FILE% >> %LOG_FILE%
echo Transfers log: %TRANSFER_LOG% >> %LOG_FILE%

echo.
echo ================================================================
echo TEST COMPLETE
echo ================================================================
echo Log file: %LOG_FILE%
echo Transfers:  %TRANSFER_LOG%
echo.
pause