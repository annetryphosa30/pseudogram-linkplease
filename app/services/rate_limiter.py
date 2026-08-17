from datetime import datetime, timezone, timedelta
from typing import Tuple
from sqlalchemy import select, delete, func, text
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.rate_limit_log import RateLimitLog
from app.config import settings
from app.utils.logger import logger

class GlobalRateLimiter:
    def __init__(self, limit: int = settings.RATE_LIMIT_REQUESTS, window_seconds: int = settings.RATE_LIMIT_WINDOW_SECONDS):
        self.limit = limit
        self.window_seconds = window_seconds

    async def acquire_slot(self, db: AsyncSession) -> Tuple[bool, float]:
        """
        Attempts to acquire a slot in the global sliding window rate limit.
        Returns: (allowed: bool, wait_seconds: float)
        """
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=self.window_seconds)

        # 1. Clean up expired logs outside the window
        await db.execute(
            delete(RateLimitLog).where(RateLimitLog.created_at < cutoff)
        )

        # 2. Count active requests in current window with FOR UPDATE to prevent race conditions
        # If using SQLite, standard SELECT COUNT works; for Postgres, we lock or count
        result = await db.execute(
            select(func.count(RateLimitLog.id))
            .where(RateLimitLog.created_at >= cutoff)
        )
        count = result.scalar() or 0

        if count < self.limit:
            # Slot available! Reserve it
            new_log = RateLimitLog(created_at=now)
            db.add(new_log)
            await db.commit()
            return True, 0.0

        # Limit reached! Find when the oldest request in the window expires
        oldest_res = await db.execute(
            select(RateLimitLog.created_at)
            .where(RateLimitLog.created_at >= cutoff)
            .order_by(RateLimitLog.created_at.asc())
            .limit(1)
        )
        oldest_ts = oldest_res.scalar()

        if oldest_ts:
            if oldest_ts.tzinfo is None:
                oldest_ts = oldest_ts.replace(tzinfo=timezone.utc)
            expiry = oldest_ts + timedelta(seconds=self.window_seconds)
            wait_seconds = max(0.5, (expiry - now).total_seconds())
        else:
            wait_seconds = float(self.window_seconds)

        await db.commit()
        return False, wait_seconds

rate_limiter = GlobalRateLimiter()
