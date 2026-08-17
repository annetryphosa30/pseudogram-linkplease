# PseudoGram / LinkPlease Production Backend Solution

A production-grade, highly reliable, distributed-systems solution for the **PseudoGram/LinkPlease** coding challenge built with **Python**, **FastAPI**, **SQLAlchemy**, and **PostgreSQL**.

---

## 1. Application Overview

The system automates direct message (DM) responses to social media comments based on creator-defined keyword rules.

- **Rule Creation (`POST /rules`)**: Defines keyword triggers (case-insensitive substring matching) and DM response messages.
- **Webhook Ingestion (`POST /webhook`)**: Validates HMAC-SHA256 signatures, deduplicates inbound webhooks in `<30ms`, persists events, and queues asynchronous DM delivery jobs.
- **Statistics API (`GET /stats`)**: Returns real-time counts (`sent`, `failed`, `queued`, `duplicates_blocked`) backed directly by durable database tables.
- **Strict Rule Uniqueness**: Ensures that **no user ever receives more than one DM for the same rule**, even under high concurrency or repeated commenting.

---

## 2. Architecture & Database Design

### Database Schema
- **`rules`**: Stores `id`, `keyword`, `dm_message`, `created_at`.
- **`events`**: Deduplication table with primary key `event_id`. Incoming webhooks with duplicate `event_id` are skipped at DB ingestion.
- **`deliveries`**: Core state machine and outbox job queue table.
  - Primary Key: `id`
  - Uniqueness Constraint: `UNIQUE(rule_id, user_id)` (Guarantees at-most-once DM delivery per user per rule at database level).
  - Uniqueness Constraint: `UNIQUE(idempotency_key)` (Ensures deterministic idempotency `dm_{rule_id}_{user_id}`).
  - Status Enum: `PENDING`, `SENDING`, `ACCEPTED`, `DELIVERED`, `RETRY_WAIT`, `FAILED`, `CANCELLED`.
  - Leasing Columns: `locked_at`, `locked_by`, `next_retry_at`.
- **`blocked_duplicates`**: Audit table recording every prevented duplicate DM attempt to yield exact `/stats` counts.
- **`deleted_comments`**: Tombstone table recording `comment_id` for out-of-order `comment.deleted` events.
- **`rate_limit_logs`**: Sliding window timestamp table enforcing the global 10 req / 60s rate limit across all workers.

---

## 3. Concurrency Safety & Duplicate Prevention

### Why Concurrent Workers Cannot Produce Duplicate DMs
1. **Database Constraint (`UNIQUE(rule_id, user_id)`)**:
   When multiple workers process events for the same `user_id` and `rule_id` simultaneously, they execute:
   ```sql
   INSERT INTO deliveries (id, rule_id, user_id, comment_id, event_id, idempotency_key, message, status, next_retry_at)
   VALUES (...)
   ```
   PostgreSQL enforces row-level lock serialization on unique index entries. Only **one** transaction succeeds; parallel transactions raise a unique constraint violation (`IntegrityError`).
2. **Atomic Fallback to `blocked_duplicates`**:
   When an `IntegrityError` is caught, the losing worker rolls back its savepoint and appends an audit record to `blocked_duplicates`. The operation increments `duplicates_blocked` in `/stats` without dispatching a second DM.

---

## 4. Queue, Rate Limiting & Retry Strategy

- **Durable Queue Outbox**: Workers claim pending jobs using `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL, preventing lock contention across workers.
- **Crash Recovery Watchdog**: If a worker container crashes while a job is in `SENDING`, a watchdog process reclaims jobs where `locked_at < NOW() - 60 seconds` and resets status to `PENDING`.
- **Global Rate Limiting (10 req / 60s)**:
  Before sending an outbound HTTP request, workers perform a sliding window reservation against `rate_limit_logs`. If 10 calls have been made in the last 60 seconds, the job is deferred (`status = RETRY_WAIT`, `next_retry_at = NOW() + wait_seconds`).
- **Retries & Exponential Backoff**:
  - **HTTP 429**: Deferred using `Retry-After` header value (default 60s).
  - **HTTP 500 / Network Errors**: Retried using exponential backoff with jitter:
    $$\text{delay} = 2^{\text{attempt\_count}} + \text{rand}(0.0, 1.0) \text{ seconds}$$
  - **HTTP 400**: Non-retryable. Status immediately transitions to `FAILED`.
  - **Max Retries**: After 5 failed attempts, status transitions to `FAILED`.

---

## 5. Signature Verification & Security

- Incoming `POST /webhook` requests read the raw request body before JSON parsing.
- Computes `HMAC-SHA256(body, PSEUDOGRAM_API_KEY)`.
- Validates against `X-PseudoGram-Signature: sha256=<hex_digest>` using `hmac.compare_digest()` to prevent timing attacks. Invalid signatures return `HTTP 401 Unauthorized`.

---

## 6. Local Setup & Verification

### Prerequisites
- Python 3.11+
- PostgreSQL or SQLite

### Installation
```bash
# 1. Clone repository & navigate into project
cd pseudogram_linkplease

# 2. Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .\.venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Copy environment variables file
cp .env.example .env
```

### Running Database Migrations
```bash
alembic upgrade head
```

### Running Application Server
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Running Automated Test Suite
```bash
pytest -v
```

---

## 7. Running 500-Event Stress Simulation

```bash
# Execute simulation against running application
python scripts/run_simulation.py http://localhost:8000
```

The simulation script:
1. Registers rule `PRICE` on the application.
2. Triggers `POST /v1/simulate/start` (500 events in 10s).
3. Monitors job queue progress and stats.
4. Fetches server-side `/truth` from PseudoGram simulator.
5. Performs exact expected vs actual diagnostic comparison for `sent`, `failed`, `queued`, and `duplicates_blocked`.

---

## 8. Deployment Commands (Docker Compose)

```bash
# Start PostgreSQL database and FastAPI web application
docker-compose up -d --build

# View logs
docker-compose logs -f web
```

---

## 9. Known Limitations

See [FAILURES.md](file:///C:/Users/tryph/.gemini/antigravity/scratch/pseudogram_linkplease/FAILURES.md) for a detailed technical breakdown of real remaining edge cases and failure modes.
