import asyncio
import random
from datetime import datetime, timezone, timedelta
from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.delivery import Delivery, DeliveryStatus
from app.clients.pseudogram_client import PseudoGramClient
from app.config import settings
from app.utils.logger import logger

def utc_now():
    return datetime.now(timezone.utc)

class ReconcilerWorker:
    def __init__(self):
        self.client = PseudoGramClient()
        self.is_running = False

    async def reconcile_once(self, db: AsyncSession):
        stmt = (
            select(Delivery)
            .where(
                Delivery.status == DeliveryStatus.ACCEPTED,
                Delivery.dm_id.isnot(None)
            )
            .limit(10)
        )
        res = await db.execute(stmt)
        deliveries = list(res.scalars().all())

        for job in deliveries:
            try:
                data = await self.client.get_dm_status(job.dm_id)
                remote_status = data.get("status")
                now = utc_now()

                if remote_status == "delivered":
                    job.status = DeliveryStatus.DELIVERED
                    job.updated_at = now
                    logger.log("info", f"Reconciled delivery {job.id} as DELIVERED", delivery_id=job.id, dm_id=job.dm_id)
                elif remote_status == "failed":
                    job.attempt_count += 1
                    job.updated_at = now
                    if job.attempt_count >= job.max_attempts:
                        job.status = DeliveryStatus.FAILED
                        logger.log("error", f"Reconciled delivery {job.id} as FAILED after max retries", delivery_id=job.id, dm_id=job.dm_id)
                    else:
                        backoff = (2 ** job.attempt_count) + random.uniform(0.0, 1.0)
                        job.status = DeliveryStatus.RETRY_WAIT
                        job.next_retry_at = now + timedelta(seconds=backoff)
                        logger.log("warning", f"Reconciled delivery {job.id} remote failure, retrying in {backoff:.2f}s", delivery_id=job.id, dm_id=job.dm_id)

                await db.commit()
            except Exception as exc:
                logger.log("error", f"Error reconciling DM {job.dm_id}: {str(exc)}", delivery_id=job.id, dm_id=job.dm_id)

    async def start(self):
        self.is_running = True
        logger.log("info", "Reconciler worker started")
        while self.is_running:
            try:
                async with AsyncSessionLocal() as db:
                    await self.reconcile_once(db)
                await asyncio.sleep(settings.RECONCILIATION_INTERVAL_SECONDS)
            except Exception as exc:
                logger.log("error", f"Error in reconciler loop: {str(exc)}")
                await asyncio.sleep(2.0)

    def stop(self):
        self.is_running = False
        logger.log("info", "Reconciler worker stopped")
