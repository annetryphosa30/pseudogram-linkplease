# FAILURES.md — Real Remaining Failure Modes & Distributed Edge Cases

This document describes four real technical failure modes and distributed systems edge cases inherent to the implementation architecture. 

---

## 1. Post-HTTP-Acceptance Crash Before DB State Persistence
- **Exact Sequence**:
  1. The worker claims a job and calls `POST /v1/dm/send`.
  2. The external PseudoGram API receives the request, queues the DM, and returns HTTP 202 `{ "dm_id": "dm_7c1f0a" }`.
  3. Before the local PostgreSQL transaction commits `status = ACCEPTED` and `dm_id = dm_7c1f0a`, the worker container experiences a hard crash (SIGKILL, hardware fault, host node termination).
- **Behavior & Mitigation**:
  - The job remains leased in `SENDING` state. The stale job watchdog reclaims the job after 60 seconds and resets status to `PENDING`.
  - On the next attempt, the worker re-executes `POST /v1/dm/send` transmitting the exact same deterministic `Idempotency-Key` (`dm_{rule_id}_{user_id}`).
  - The external API returns the original `dm_id` without resending the message.
- **Edge Case Limitation**:
  - If the external API fails to persist its idempotency key state due to an upstream database failure or cluster failover, a duplicate DM could be dispatched downstream.

---

## 2. Global Rate Limiter Database Lock Contention Under Severe Load
- **Exact Sequence**:
  - 500 inbound webhook events arrive within 10 seconds. Multiple concurrent background workers attempt to acquire outbound DM slots simultaneously by executing:
    ```sql
    DELETE FROM rate_limit_logs WHERE created_at < NOW() - INTERVAL '60 seconds';
    SELECT COUNT(*) FROM rate_limit_logs;
    ```
- **Behavior & Mitigation**:
  - Webhook ingestion remains completely unimpeded (`<30ms`) because it only appends raw events to PostgreSQL.
  - However, multiple worker threads competing for `rate_limit_logs` rows will experience transactional lock wait overhead in PostgreSQL.
- **Edge Case Limitation**:
  - High lock contention on `rate_limit_logs` can cause worker polling queries to slow down, increasing the total time required to drain all 500 queued jobs (though rate-limit compliance remains 100% strictly enforced).

---

## 3. Delayed `comment.deleted` Webhook Arriving After DM Dispatch
- **Exact Sequence**:
  1. User U1 posts a matching comment C1.
  2. Webhook `comment.created` arrives and worker immediately dispatches the DM. The job transitions to `ACCEPTED` / `DELIVERED`.
  3. User U1 deletes comment C1 2 seconds later, but the external webhook infrastructure experiences network delay and delivers `comment.deleted` 5 minutes later.
- **Behavior & Mitigation**:
  - The `comment.deleted` handler inserts `cmt_9f2a7c` into `deleted_comments` and attempts to cancel pending jobs:
    ```sql
    UPDATE deliveries SET status = 'CANCELLED' 
    WHERE comment_id = :comment_id AND status IN ('PENDING', 'RETRY_WAIT');
    ```
  - Because the job is already `ACCEPTED` or `DELIVERED`, the state is preserved and not corrupted.
- **Edge Case Limitation**:
  - The system cannot recall or unsend a DM that has already been accepted by the external provider, as the mock API provides no DM deletion or recall endpoint.

---

## 4. Upstream Outage Exceeding Exponential Backoff Retry Budget
- **Exact Sequence**:
  - The PseudoGram external API experiences a prolonged outage (returning continuous HTTP 500 errors or network timeouts) lasting several hours.
- **Behavior & Mitigation**:
  - Outbox workers retry jobs with exponential backoff + random jitter ($2^{\text{attempt}} + \text{rand}(0,1)$ seconds).
  - After `MAX_RETRIES = 5` attempts, the delivery state transitions to `FAILED`.
- **Edge Case Limitation**:
  - Once marked `FAILED`, automatic retries cease to prevent infinite worker loop consumption. If the external API recovers after 4 hours, those deliveries remain in `FAILED` status unless an operator executes a manual database query or administrative recovery script to reset `status = 'PENDING'` and `attempt_count = 0`.
