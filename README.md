# Distributed Simple Banking Transfer System

**Course:** Distributed Database Systems (Fall 2026)  
**Institution:** Faculty of Computers and Data Sciences, Alexandria University  
**Professor:** Dr. Hatem  
**Teaching Assistants:** Eng. Zeina Sherif, Aly Sewelam  
**Deadline:** December 21, 2026  

---

## Project Overview

A backend REST API for a simple banking transfer system built on **CockroachDB v23.1** (distributed SQL database).  
The system demonstrates:
- Distributed SQL with 3-node CockroachDB cluster
- Fault tolerance and connection failover via HAProxy
- Transaction retry on serialization failures (error code 40001) with exponential backoff
- Idempotent fund transfers
- Containerized deployment with Docker and Docker Compose
- Load testing with concurrent transactions

---

## Architecture

```
+-------------+      +-------------+      +-------------+
|   Client    |      |  Load       |      |  HAProxy    |
|  (cURL,     |      |  Tester     |      |  (Port 5433)|
|   Postman)  |      |  (Python)   |      +------+------+
+------+------+      +------+------+         |
       |                   |          +------+------+
       |                   |          |      |      |
       v                   v          v      v      v
+-------------+  +-------------+  +----------+ +----------+ +----------+
|    App      |  |             |  |  roach1  |  |  roach2  |  |  roach3  |
| (FastAPI    |  |             |  |  Cockroach| | Cockroach| | Cockroach|
|  Port 8000) |  |             |  |  DB Node 1| | DB Node 2| | DB Node 3|
+-------------+  +-------------+  +----------+ +----------+ +----------+
```

### Container Services

| Service | Container Name | Port | Description |
|---------|---------------|------|-------------|
| CockroachDB Node 1 | `roach1` | 26257 / 8081 | DB node 1 (Admin UI: 8081) |
| CockroachDB Node 2 | `roach2` | 26257 / 8082 | DB node 2 (Admin UI: 8082) |
| CockroachDB Node 3 | `roach3` | 26257 / 8083 | DB node 3 (Admin UI: 8083) |
| HAProxy | `haproxy` | 5433 / 8080 | Load balancer (DB: 5433, Stats: 8080) |
| Application | `app` | 8000 | FastAPI REST API |
| Load Tester | `load-tester` | - | Concurrent transfer tester |

---

## Prerequisites

- **Docker Desktop** (Windows) with Docker Compose
- **PowerShell** (for all commands)
- **Python 3.11+** (for local development without Docker)
- **git**

---

## Quick Start (Docker)

All commands must be run in **PowerShell** from the project root directory.

### 1. Start the entire cluster

```powershell
docker compose up -d
```

This starts:
- 3 CockroachDB nodes (roach1, roach2, roach3)
- HAProxy load balancer
- FastAPI application

### 2. Check that all services are running

```powershell
docker compose ps
```

### 3. View logs

```powershell
# View application logs
docker compose logs -f app

# View database logs
docker compose logs -f roach1

# View all logs
docker compose logs -f
```

### 4. Access CockroachDB Admin UI

Open your browser to:
- http://localhost:8081 (roach1)
- http://localhost:8082 (roach2)
- http://localhost:8083 (roach3)

### 5. Access HAProxy Stats

http://localhost:8080 (user: admin, pass: admin)

---

## API Endpoints

### Create Account
```powershell
curl -X POST "http://localhost:8000/accounts" `
  -H "Content-Type: application/json" `
  -d '{"owner_name": "John Doe", "initial_balance": "1000.00"}'
```

### Get Account
```powershell
curl -X GET "http://localhost:8000/accounts/{account_id}"
```

### Transfer Funds (Idempotent)
```powershell
curl -X POST "http://localhost:8000/transfers" `
  -H "Content-Type: application/json" `
  -d '{
    "from_id": "{from_account_uuid}",
    "to_id": "{to_account_uuid}",
    "amount": "100.00",
    "idempotency_key": "{unique_uuid}"
  }'
```

### Get Transaction History
```powershell
curl -X GET "http://localhost:8000/transactions/{account_id}"
```

### Health Check
```powershell
curl -X GET "http://localhost:8000/health"
```

---

## Stress Tests & Fault Tolerance

### 7.1 Node Failure Demonstration

While the application is processing transfers, simulate a node crash:

```powershell
# Stop roach2 to simulate node failure
docker compose stop roach2

# Observe: HAProxy stops routing to roach2, app continues via roach1/roach3
docker compose logs -f app

# Restart the node
docker compose start roach2
```

**Expected Result:** The cluster loses a node but recovers. HAProxy routes traffic to remaining nodes. The application experiences brief timeouts but automatically recovers.

### 7.2 Concurrent Insertions (Load Testing)

```powershell
# Run the load tester
docker compose up load-tester

# Or run it standalone with custom parameters
docker compose run --rm load-tester
```

The load tester fires concurrent transfers that intentionally trigger CockroachDB serialization errors. The application's retry logic catches these errors and retries with exponential backoff.

**Expected Result:** Serialization errors (40001) are caught and retried successfully. The CockroachDB Admin UI shows load distributed across all 3 nodes.

---

## Local Development (Without Docker)

### Step 1: Create and activate virtual environment

```powershell
# Create the environment
python -m venv venv

# Activate the environment (PowerShell)
.\venv\Scripts\Activate.ps1

# If script execution is blocked:
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
.\venv\Scripts\Activate.ps1
```

### Step 2: Install requirements

```powershell
pip install -r requirements.txt
```

### Step 3: Run the application locally

You need a running CockroachDB instance (or use Docker for just the DB):

```powershell
uvicorn app.main:app --reload
```

The API will be available at http://localhost:8000

---

## Stopping and Cleaning Up

```powershell
# Stop all services
docker compose stop

# Tear down and delete volumes (WARNING: deletes all data)
docker compose down -v
```

---

## Key Implementation Details

### 1. Serialization Failure Retry (`app/database.py`)

The `execute_with_retry` method catches `psycopg.errors.SerializationFailure` (error code 40001) and retries the transaction with exponential backoff:

- **Max retries:** 10
- **Base delay:** 100ms
- **Max delay:** 5 seconds
- **Jitter:** Added to prevent thundering herd

### 2. Idempotent Transfers (`app/database.py`)

The `transfer_funds` method checks the `idempotency_key` before processing:
1. If the key already exists in the `transactions` table, the original result is returned without any balance changes
2. If the key is new, the transfer proceeds within a transaction with `SELECT ... FOR UPDATE` row locking
3. On network retry with the same key, no double-spending occurs

### 3. Connection Failover (`haproxy/haproxy.cfg`)

The application connects to CockroachDB exclusively through HAProxy on port 5433. HAProxy balances connections across all 3 nodes and automatically stops routing to failed nodes.

### 4. Distributed Schema (`init-sql/init.sql`)

- UUID primary keys prevent hotspots by distributing data evenly across nodes
- Indexes on `from_account_id`, `to_account_id`, and `idempotency_key` for fast lookups

---

## Project Structure

```
Distrbuted database/
├── docker-compose.yml        # Docker Compose orchestration
├── Dockerfile                # App container image
├── requirements.txt          # Python dependencies
├── README.md                 # This file
├── init-sql/
│   └── init.sql              # Database schema
├── haproxy/
│   └── haproxy.cfg           # HAProxy configuration
├── app/
│   ├── __init__.py
│   ├── main.py               # FastAPI application & endpoints
│   ├── database.py           # DB layer with retry + idempotency
│   └── models.py             # Pydantic models
└── load-tester/
    └── load_test.py          # Concurrent load testing script
```

---

## Deliverables

1. **Database Schema & ERD** - `init-sql/init.sql`
2. **GitHub Repository** - All source code, Docker files, and README
3. **PDF Report** - Design process, ERD, retry/idempotency implementation, stress test screenshots
4. **Submission Form** - Team members and repo link