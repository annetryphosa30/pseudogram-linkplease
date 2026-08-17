import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, patch
from sqlalchemy import select, func
from app.models.delivery import Delivery, DeliveryStatus
from app.models.rate_limit_log import RateLimitLog
from app.workers.outbox_worker import OutboxWorker
from app.clients.pseudogram_client import PseudoGramAPIError
from app.services.rate_limiter import GlobalRateLimiter

@pytest.mark.asyncio
async def test_global_rate_limiter(db_session):
    limiter = GlobalRateLimiter(limit=3, window_seconds=60)

    res1, w1 = await limiter.acquire_slot(db_session)
    assert res1 is True
    assert w1 == 0.0

    res2, w2 = await limiter.acquire_slot(db_session)
    assert res2 is True

    res3, w3 = await limiter.acquire_slot(db_session)
    assert res3 is True

    res4, w4 = await limiter.acquire_slot(db_session)
    assert res4 is False
    assert w4 > 0.0

@pytest.mark.asyncio
async def test_worker_transient_error_retry(db_session):
    job = Delivery(
        id="del_test_retry_1",
        rule_id="r1",
        user_id="u1",
        comment_id="c1",
        event_id="e1",
        idempotency_key="dm_r1_u1",
        message="Test msg",
        status=DeliveryStatus.PENDING,
        attempt_count=0,
        max_attempts=3
    )
    db_session.add(job)
    await db_session.commit()

    worker = OutboxWorker(worker_id="test_w1")

    with patch.object(worker.client, "send_dm", new_callable=AsyncMock) as mock_send:
        mock_send.side_effect = PseudoGramAPIError(500, "Internal error")
        await worker.run_once(db=db_session)

    await db_session.refresh(job)
    assert job.status == DeliveryStatus.RETRY_WAIT
    assert job.attempt_count == 1
    retry_at = job.next_retry_at.replace(tzinfo=timezone.utc) if job.next_retry_at.tzinfo is None else job.next_retry_at
    assert retry_at > datetime.now(timezone.utc) - timedelta(seconds=1)

@pytest.mark.asyncio
async def test_worker_unrecoverable_error_400(db_session):
    job = Delivery(
        id="del_test_400",
        rule_id="r2",
        user_id="u2",
        comment_id="c2",
        event_id="e2",
        idempotency_key="dm_r2_u2",
        message="Test msg",
        status=DeliveryStatus.PENDING,
        attempt_count=0
    )
    db_session.add(job)
    await db_session.commit()

    worker = OutboxWorker(worker_id="test_w2")
    with patch.object(worker.client, "send_dm", new_callable=AsyncMock) as mock_send:
        mock_send.side_effect = PseudoGramAPIError(400, "Malformed request")
        await worker.run_once(db=db_session)

    await db_session.refresh(job)
    assert job.status == DeliveryStatus.FAILED
    assert "Malformed request" in job.error_message

@pytest.mark.asyncio
async def test_stale_job_watchdog_recovery(db_session):
    stale_time = datetime.now(timezone.utc) - timedelta(seconds=120)
    stale_job = Delivery(
        id="del_stale_1",
        rule_id="r3",
        user_id="u3",
        comment_id="c3",
        event_id="e3",
        idempotency_key="dm_r3_u3",
        message="Stale job",
        status=DeliveryStatus.SENDING,
        locked_at=stale_time,
        locked_by="crashed_worker"
    )
    db_session.add(stale_job)
    await db_session.commit()

    worker = OutboxWorker()
    await worker.recover_stale_jobs(db_session)

    await db_session.refresh(stale_job)
    assert stale_job.status == DeliveryStatus.PENDING
    assert stale_job.locked_at is None
    assert stale_job.locked_by is None
