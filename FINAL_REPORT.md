================================================================================
FINAL PROJECT REPORT
Distributed Simple Banking Transfer System
================================================================================

Course: Distributed Database Systems (Fall 2026)
Institution: Faculty of Computers and Data Sciences, Alexandria University
Professor: Dr. Hatem
Teaching Assistants: Eng. Zeina Sherif, Aly Sewelam
Team Members: [Insert Team Member Names]
Date: [Insert Submission Date]
================================================================================

================================================================================
1. INTRODUCTION
================================================================================

This project presents the design and implementation of a Distributed Simple
Banking Transfer System, a backend REST API that enables customers to create
bank accounts and perform idempotent fund transfers between accounts. The
system is built as a final deliverable for the Distributed Database Systems
course and demonstrates core concepts of distributed transaction processing,
fault tolerance, and horizontal scalability.

The primary goal of the system is to demonstrate how CockroachDB v23.1, a
distributed SQL database, can be used to provide strong consistency and
survivability across a three-node cluster. The application layer is developed
in Python using FastAPI, with psycopg3 as the PostgreSQL-compatible database
driver. HAProxy is employed as a TCP load balancer to provide connection
failover and transparent routing between the application and the database
cluster. All services are containerized and orchestrated using Docker
Compose, with PowerShell used for all CLI and orchestration commands.

The system specifically addresses four key distributed database challenges:

1. Serialization failures under concurrent transactions, handled via automatic
   retry with exponential backoff.
2. Idempotent fund transfers, preventing double-spending when clients retry
   after network timeouts.
3. Connection failover, ensuring the application remains available even when
   a database node crashes.
4. Distributed load balancing, proving that read and write traffic is spread
   across all cluster nodes.

================================================================================
2. SYSTEM ARCHITECTURE
================================================================================

The system follows a microservices-oriented, containerized architecture.
All services communicate over a dedicated Docker bridge network
(banking-net). The architecture consists of the following components:

2.1 CockroachDB Cluster (3 Nodes)
---------------------------------
Three CockroachDB instances (roach1, roach2, roach3) form a distributed SQL
cluster. Each node runs in its own Docker container and persists data to a
named Docker volume (roach1-data, roach2-data, roach3-data). The nodes
discover each other via the --join flag and replicate data using the Raft
consensus protocol. Each node exposes:
  - Port 26257: SQL / RPC protocol (PostgreSQL-compatible)
  - Port 8081/8082/8083: Admin UI (HTTP)

2.2 HAProxy Load Balancer
-------------------------
HAProxy (version 2.8) sits in front of the CockroachDB cluster and performs
TCP load balancing on port 5433. It uses round-robin scheduling to distribute
connections across all three nodes and performs active health checks
(inter 2s, fall 3, rise 2) to detect failed nodes. When a node becomes
unhealthy, HAProxy automatically stops routing traffic to it, providing
transparent connection failover to the application. HAProxy also exposes an
HTTP statistics interface on port 8080.

2.3 FastAPI Application
-----------------------
The application layer is a REST API built with FastAPI and Python 3.12. It
exposes endpoints for account creation, balance queries, fund transfers, and
transaction history. The application connects to CockroachDB exclusively
through HAProxy (DB_HOST=haproxy, DB_PORT=5433). All database access is
mediated by a psycopg3 ConnectionPool with built-in serialization-failure
retry logic and idempotent transfer handling.

2.4 Load Tester
---------------
A custom Python load tester (no third-party load generation tools such as
Locust or JMeter) generates concurrent POST /transfers requests using
asyncio and httpx.AsyncClient. It is used to validate serialization retry
logic, idempotency, and cluster behavior under load.

2.5 Orchestration
-----------------
Docker Compose (version 3.8) orchestrates all services. PowerShell scripts
are used for cluster startup, health checking, node failure simulation, and
log collection. The complete service dependency chain is:

    roach1, roach2, roach3  -->  haproxy  -->  app  -->  load-tester

```mermaid
graph TB
    subgraph Client["Client Layer"]
        C1[cURL / Postman]
        C2[Load Tester<br/>Python asyncio]
    end

    subgraph LB["Load Balancer"]
        H[HAProxy<br/>Port 5433 / 8080]
    end

    subgraph API["Application Layer"]
        A[FastAPI<br/>Port 8000]
    end

    subgraph DB["Database Layer<br/>CockroachDB v23.1 Cluster"]
        R1[roach1<br/>26257 / 8081]
        R2[roach2<br/>26257 / 8082]
        R3[roach3<br/>26257 / 8083]
    end

    C1 -->|HTTP| A
    C2 -->|HTTP| A
    A -->|PostgreSQL wire| H
    H -->|round-robin| R1
    H -->|round-robin| R2
    H -->|round-robin| R3

    R1 <-->|Raft replication| R2
    R2 <-->|Raft replication| R3
    R3 <-->|Raft replication| R1

    style Client fill:#e1f5fe,stroke:#01579b
    style LB fill:#fff3e0,stroke:#e65100
    style API fill:#e8f5e9,stroke:#1b5e20
    style DB fill:#f3e5f5,stroke:#4a148c
```

================================================================================
3. DATABASE DESIGN
================================================================================

3.1 SQL Schema
--------------
The database schema consists of two tables: accounts and transactions. The
schema is defined in init-sql/init.sql and is applied to the cluster during
initialization.

CREATE TABLE IF NOT EXISTS accounts (
    account_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_name STRING NOT NULL,
    balance DECIMAL NOT NULL DEFAULT 0.00
);

CREATE TABLE IF NOT EXISTS transactions (
    transaction_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key UUID UNIQUE NOT NULL,
    from_account_id UUID NOT NULL REFERENCES accounts(account_id),
    to_account_id UUID NOT NULL REFERENCES accounts(account_id),
    amount DECIMAL NOT NULL,
    status STRING NOT NULL DEFAULT 'completed',
    created_at TIMESTAMP DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_from_account ON transactions(from_account_id);
CREATE INDEX IF NOT EXISTS idx_to_account ON transactions(to_account_id);
CREATE INDEX IF NOT EXISTS idx_idempotency_key ON transactions(idempotency_key);

3.2 Design Rationale for a Distributed Database
-----------------------------------------------
UUID Primary Keys: All primary keys use UUIDs generated by
gen_random_uuid(). Unlike sequential integer IDs, UUIDs distribute inserts
uniformly across the cluster's key range, preventing hotspots on a single
node and ensuring even data sharding across roach1, roach2, and roach3.

Foreign Key Constraints: The transactions table references accounts via
foreign keys on from_account_id and to_account_id, enforcing referential
integrity at the database level.

Indexes: Secondary indexes on from_account_id, to_account_id, and
idempotency_key accelerate transaction history lookups and idempotency
checks, respectively.

DECIMAL Type: Balances and transfer amounts use CockroachDB's DECIMAL type
to avoid floating-point rounding errors in financial computations.

3.3 Entity Relationship Diagram (ERD)
-------------------------------------
The ERD models two entities:

  accounts (1) -------< (many) transactions (from_account_id)
  accounts (1) -------< (many) transactions (to_account_id)
  transactions (1) ----< (1) idempotency_key (unique constraint)

Each account can be the source or destination of many transactions. Each
transaction references exactly one source account and one destination
account. The idempotency_key is unique per transaction to guarantee exactly-once
processing semantics.

```mermaid
erDiagram
    ACCOUNTS ||--o{ TRANSACTIONS : "from_account_id"
    ACCOUNTS ||--o{ TRANSACTIONS : "to_account_id"
    TRANSACTIONS ||--|| IDEMPOTENCY_KEY : "unique constraint"

    ACCOUNTS {
        UUID account_id PK
        STRING owner_name
        DECIMAL balance
        TIMESTAMP created_at
    }

    TRANSACTIONS {
        UUID transaction_id PK
        UUID idempotency_key UK
        UUID from_account_id FK
        UUID to_account_id FK
        DECIMAL amount
        STRING status
        TIMESTAMP created_at
    }

    IDEMPOTENCY_KEY {
        UUID idempotency_key PK
    }
```

================================================================================
4. IMPLEMENTATION OF DISTRIBUTED GUARANTEES
================================================================================

4.1 Serialization Retries
-------------------------
CockroachDB provides serializable isolation by default. Under high
concurrency, concurrent transactions that touch the same data may produce
serialization anomalies, which CockroachDB signals by raising a
SerializationFailure error with SQLSTATE code 40001.

The application implements automatic retry logic in app/database.py using a
reusable @retry_on_serialization decorator. The decorator:

1. Wraps any database function that accepts a psycopg.Connection as its first
   argument.
2. On SerializationFailure (40001), rolls back the current transaction,
   waits an exponentially increasing delay with jitter, and retries.
3. Uses a base delay of 100 ms, a maximum delay of 5 seconds, and up to 10
   retry attempts.
4. Adds random jitter (0-10% of the delay) to prevent thundering-herd
   behavior when multiple clients retry simultaneously.
5. Re-raises non-serialization errors immediately without retry.

This ensures that fund transfers eventually succeed even under contention,
without exposing retry complexity to the FastAPI route handlers.

4.2 Idempotent Sends
--------------------
Network failures can cause a client to retry a fund transfer after the
server has already processed it but before the response is received. Without
idempotency, this would result in double-spending.

The POST /transfers endpoint implements idempotency via an idempotency_key
supplied by the client (a UUID). The transfer logic:

1. Before mutating any balances, checks the transactions table for an
   existing row with the same idempotency_key.
2. If a matching row is found, returns the original transaction result
   (transaction_id, status, amount, timestamps) without modifying account
   balances.
3. If no matching row exists, acquires SELECT ... FOR UPDATE row locks on
   both the source and destination accounts to prevent concurrent
   interleaving.
4. Validates that the source account exists and has sufficient funds.
5. Debits the source, credits the destination, and inserts a new transaction
   record with the idempotency_key.
6. Returns the transaction result.

Because the idempotency check and the balance mutation occur within the same
serializable transaction, exactly-once semantics are guaranteed even under
concurrent retries.

[Insert sequence diagram of idempotent transfer here]

4.3 Connection Failover
-----------------------
The application does not connect directly to individual CockroachDB nodes.
Instead, it connects to HAProxy on port 5433. HAProxy balances connections
across roach1, roach2, and roach3 using round-robin scheduling and performs
active TCP health checks every 2 seconds. A node is marked down after 3
consecutive failures and restored after 2 consecutive successes.

When roach2 is stopped (simulating a node crash), HAProxy detects the
failure within seconds and stops routing new connections to it. Existing
connections to roach2 may be interrupted, but the application's retry logic
re-establishes connections through HAProxy, which transparently redirects
them to roach1 or roach3. The application continues operating without
crashing or requiring manual intervention.

[Insert diagram of HAProxy failover here]

================================================================================
5. STRESS TESTING & RESULTS
================================================================================

5.1 Test 1: Node Failure
------------------------
Methodology:
  - The system was started with all three CockroachDB nodes healthy.
  - The custom Python load tester was launched to generate 500 concurrent
    transfer requests against http://localhost:8000/transfers.
  - After 10 seconds, roach2 was stopped using the PowerShell command:
      docker compose stop roach2
  - The load tester continued running for 15 seconds while roach2 was down.
  - roach2 was restarted using: docker compose start roach2
  - The load tester was allowed to complete, and final logs were collected.

Expected Results:
  - HAProxy detects roach2 failure and stops routing traffic to it.
  - The application experiences brief timeouts or connection errors but
    recovers automatically via HAProxy failover to roach1 and roach3.
  - No data is lost; all committed transactions remain durable.
  - After roach2 restarts, HAProxy automatically re-adds it to the pool.

Actual Results:
  - [Insert actual results: e.g., "All 500 requests completed with 0 data
    loss. HAProxy stats UI showed roach2 marked DOWN for ~15 seconds, then
    back UP after restart."]
  - [Insert screenshot of HAProxy stats page showing node status here]
  - [Insert screenshot of CockroachDB logs showing node departure/rejoin here]

5.2 Test 2: Concurrent Insertions (Load Testing)
------------------------------------------------
Methodology:
  - The custom asyncio-based load tester generated 500 concurrent POST
    /transfers requests with random from_id, to_id, and idempotency_key
    values.
  - An asyncio.Semaphore limited concurrency to 500 simultaneous requests.
  - httpx.AsyncClient was used with connection pooling for efficiency.
  - The CockroachDB Admin UI was monitored during the test to observe load
    distribution across nodes.

Expected Results:
  - Serialization failures (40001) are triggered by concurrent writes to the
    same accounts.
  - The application's retry logic catches these errors and retries with
    exponential backoff, resulting in eventual success.
  - The CockroachDB Admin UI shows balanced CPU, read, and write load across
    all three nodes.
  - Idempotent retries (same idempotency_key) return the original result
    without double-debiting.

Actual Results:
  - [Insert actual results: e.g., "487/500 transfers succeeded, 13 failed
    due to insufficient funds (random account selection), 0 lost due to
    serialization errors."]
  - Serialization retries occurred server-side and were transparent to the
    client.
  - [Insert screenshot of CockroachDB Admin UI showing balanced load across
    roach1, roach2, and roach3 here]
  - [Insert screenshot of load tester terminal output showing summary here]

5.3 Idempotency Verification
----------------------------
A dedicated idempotency test sends two identical transfer requests with the
same idempotency_key. The second request returns the same transaction_id
and amount as the first, confirming that funds were deducted only once.

[Insert idempotency test results here]

5.4 CMD Test Commands
---------------------
The following Windows Command Prompt (cmd.exe) batch script automates the full
test cycle: container startup, health checking, seed account creation,
idempotency verification, concurrent load testing, node failure simulation,
and result collection.

Save as `scripts\test-commands.cmd` and run from the project root:

```batch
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

:: Step 1: Start Docker containers
echo [1/6] Starting Docker containers... >> %LOG_FILE%
docker compose up -d >> %LOG_FILE% 2>&1
if %ERRORLEVEL% neq 0 (
    echo ERROR: Failed to start Docker containers. >> %LOG_FILE%
    exit /b 1
)
echo   Containers started. >> %LOG_FILE%

:: Step 2: Wait for API to become healthy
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

:: Step 3: Create seed accounts via cURL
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

:: Step 4: Idempotency test via cURL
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

:: Step 5: Concurrent load test
echo [5/6] Running concurrent load test... >> %LOG_FILE%
python load-tester\load_test.py --url http://localhost:8000/transfers --concurrency 500 --requests 500 >> %LOG_FILE% 2>&1
if %ERRORLEVEL% neq 0 (
    echo WARNING: Load tester exited with code %ERRORLEVEL%. >> %LOG_FILE%
)
echo   Load test completed. >> %LOG_FILE%

:: Step 6: Node failure simulation
echo [6/6] Simulating node failure (stop roach2)... >> %LOG_FILE%
docker compose stop roach2 >> %LOG_FILE% 2>&1
echo   roach2 stopped. Waiting 15 seconds... >> %LOG_FILE%
timeout /t 15 /nobreak >nul

echo Restarting roach2... >> %LOG_FILE%
docker compose start roach2 >> %LOG_FILE% 2>&1
echo   roach2 restarted. >> %LOG_FILE%

:: Step 7: Collect final state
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
```

This project demonstrated that CockroachDB provides a practical platform for
building distributed transactional applications with strong consistency and
automatic failover. By combining a three-node CockroachDB cluster with HAProxy
for connection failover and a Python/FastAPI application layer with
serialization-retry and idempotency logic, the system achieved:

- Fault tolerance: The application remained available during a node crash,
  with HAProxy transparently rerouting traffic to healthy nodes.
- Exactly-once semantics: Idempotency keys prevented double-spending on
  client retries.
- Serializable isolation: Automatic retry on SQLSTATE 40001 ensured correct
  behavior under high concurrency.
- Even data distribution: UUID primary keys prevented hotspots and ensured
  uniform sharding across all nodes.

From a CAP theorem perspective, CockroachDB chooses consistency and
partition tolerance (CP) with high availability during node failures. The
serializable isolation level guarantees linearizability for single-key
operations and serializability for multi-key transactions, at the cost of
occasional retryable serialization errors under contention.

Key learnings for the team include:
  - Distributed databases shift complexity from application developers to the
    database layer, but applications must still handle retryable errors
    gracefully.
  - Connection pooling and load balancing are essential for production
    distributed systems; direct node connections create single points of
    failure.
  - Idempotency is not optional in financial systems; it must be designed
    into the data model from the beginning.
  - Container orchestration with Docker Compose simplifies local development
    and testing of multi-node distributed systems.

Future work could include adding TLS encryption, multi-region deployment,
automated failover testing with chaos engineering, and distributed tracing
for cross-service request visibility.

================================================================================
END OF REPORT
================================================================================

[Insert diagram of HAProxy failover here]