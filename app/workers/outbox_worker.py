import asyncio
import os
import random
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Callable
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.delivery import Delivery, DeliveryStatus
from app.clients.pseudogram_client import PseudoGramClient, PseudoGramAPIError
from app.services.rate_limiter import rate_limiter
from app.config import settings
from app.utils.logger import logger

def utc_now():
    return datetime.now(timezone.utc)

class OutboxWorker:
    def __init__(self, worker_id: Optional[str] = None, session_factory: Optional[Callable[[], AsyncSession]] = None):
        self.worker_id = worker_id or f"worker_{os.getpid()}_{uuid.uuid4().hex[:6]}"
        self.session_factory = session_factory or AsyncSessionLocal
        self.client = PseudoGramClient()
        self.is_running = False

    async def fetch_and_lease_jobs(self, db: AsyncSession, batch_size: int = 5) -> List[Delivery]:
        now = utc_now()
        stmt = (
            select(Delivery)
            .where(
                Delivery.status.in_([DeliveryStatus.PENDING, DeliveryStatus.RETRY_WAIT]),
                Delivery.next_retry_at <= now
            )
            .order_by(Delivery.created_at.asc())
            .limit(batch_size)
        )
        
        if not settings.DATABASE_URL.startswith("sqlite"):
            stmt = stmt.with_for_update(skip_locked=True)

        res = await db.execute(stmt)
        jobs = list(res.scalars().all())

        if not jobs:
            return []

        for job in jobs:
            job.status = DeliveryStatus.SENDING
            job.locked_at = now
            job.locked_by = self.worker_id

        await db.commit()
        return jobs

    async def process_job(self, db: AsyncSession, job: Delivery):
        allowed, wait_seconds = await rate_limiter.acquire_slot(db)
        if not allowed:
            now = utc_now()
            job.status = DeliveryStatus.RETRY_WAIT
            job.next_retry_at = now + timedelta(seconds=wait_seconds)
            job.locked_at = None
            job.locked_by = None
            await db.commit()
            logger.log("info", f"Rate limit deferred job {job.id} by {wait_seconds:.2f}s", delivery_id=job.id)
            return

        try:
            res = await self.client.send_dm(
                recipient_user_id=job.user_id,
                message=job.message,
                comment_id=job.comment_id,
                idempotency_key=job.idempotency_key
            )
            now = utc_now()
            job.status = DeliveryStatus.ACCEPTED
            job.dm_id = res.get("dm_id")
            job.error_message = None
            job.locked_at = None
            job.locked_by = None
            job.updated_at = now
            await db.commit()
            logger.log("info", f"Successfully dispatched DM for delivery {job.id}", delivery_id=job.id, dm_id=job.dm_id)

        except PseudoGramAPIError as err:
            now = utc_now()
            job.attempt_count += 1
            job.error_message = err.detail
            job.locked_at = None
            job.locked_by = None
            job.updated_at = now

            if err.status_code == 400 or job.attempt_count >= job.max_attempts:
                job.status = DeliveryStatus.FAILED
                logger.log("error", f"Delivery {job.id} permanently FAILED: {err.detail}", delivery_id=job.id, attempt=job.attempt_count)
            elif err.status_code == 429:
                retry_delay = err.retry_after or 60
                job.status = DeliveryStatus.RETRY_WAIT
                job.next_retry_at = now + timedelta(seconds=retry_delay)
                logger.log("warning", f"Delivery {job.id} rate-limited, retrying in {retry_delay}s", delivery_id=job.id, attempt=job.attempt_count)
            else:
                backoff = (2 ** job.attempt_count) + random.uniform(0.0, 1.0)
                job.status = DeliveryStatus.RETRY_WAIT
                job.next_retry_at = now + timedelta(seconds=backoff)
                logger.log("warning", f"Delivery {job.id} transient error, retrying in {backoff:.2f}s", delivery_id=job.id, attempt=job.attempt_count)

            await db.commit()

    async def recover_stale_jobs(self, db: AsyncSession):
        now = utc_now()
        cutoff = now - timedelta(seconds=settings.WORKER_LEASE_TIMEOUT_SECONDS)
        await db.execute(
            update(Delivery)
            .where(
                Delivery.status == DeliveryStatus.SENDING,
                Delivery.locked_at < cutoff
            )
            .values(
                status=DeliveryStatus.PENDING,
                locked_at=None,
                locked_by=None,
                updated_at=now
            )
        )
        await db.commit()

    async def run_once(self, db: Optional[AsyncSession] = None):
        if db is not None:
            await self.recover_stale_jobs(db)
            jobs = await self.fetch_and_lease_jobs(db)
            for job in jobs:
                await self.process_job(db, job)
            return len(jobs)

        async with self.session_factory() as session:
            await self.recover_stale_jobs(session)
            jobs = await self.fetch_and_lease_jobs(session)
            for job in jobs:
                await self.process_job(session, job)
            return len(jobs)

    async def start(self):
        self.is_running = True
        logger.log("info", f"Outbox worker {self.worker_id} started")
        while self.is_running:
            try:
                count = await self.run_once()
                if count == 0:
                    await asyncio.sleep(settings.WORKER_POLL_INTERVAL)
            except Exception as exc:
                logger.log("error", f"Error in outbox worker loop: {str(exc)}")
                await asyncio.sleep(1.0)

    def stop(self):
        self.is_running = False
        logger.log("info", f"Outbox worker {self.worker_id} stopped")
