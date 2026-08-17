from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.delivery import Delivery, DeliveryStatus
from app.models.blocked_duplicate import BlockedDuplicate
from app.schemas.stats import StatsResponse

async def get_stats(db: AsyncSession) -> StatsResponse:
    """
    Computes durable statistics directly from database queries.
    """
    # 1. Count sent (DELIVERED or ACCEPTED)
    sent_query = select(func.count(Delivery.id)).where(
        Delivery.status.in_([DeliveryStatus.DELIVERED, DeliveryStatus.ACCEPTED])
    )
    sent_res = await db.execute(sent_query)
    sent_count = sent_res.scalar() or 0

    # 2. Count failed
    failed_query = select(func.count(Delivery.id)).where(
        Delivery.status == DeliveryStatus.FAILED
    )
    failed_res = await db.execute(failed_query)
    failed_count = failed_res.scalar() or 0

    # 3. Count queued (PENDING, SENDING, RETRY_WAIT)
    queued_query = select(func.count(Delivery.id)).where(
        Delivery.status.in_([
            DeliveryStatus.PENDING,
            DeliveryStatus.SENDING,
            DeliveryStatus.RETRY_WAIT
        ])
    )
    queued_res = await db.execute(queued_query)
    queued_count = queued_res.scalar() or 0

    # 4. Count duplicates blocked
    blocked_query = select(func.count(BlockedDuplicate.id))
    blocked_res = await db.execute(blocked_query)
    blocked_count = blocked_res.scalar() or 0

    return StatsResponse(
        sent=sent_count,
        failed=failed_count,
        queued=queued_count,
        duplicates_blocked=blocked_count
    )
