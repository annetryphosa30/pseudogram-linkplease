import json
import pytest
from httpx import AsyncClient
from app.models.delivery import Delivery, DeliveryStatus
from app.models.blocked_duplicate import BlockedDuplicate
from app.config import settings
from tests.test_webhook import compute_signature

@pytest.mark.asyncio
async def test_get_stats_correctness(async_client: AsyncClient, db_session):
    # Setup dummy data in DB
    d1 = Delivery(id="d1", rule_id="r1", user_id="u1", comment_id="c1", event_id="e1", idempotency_key="k1", message="m", status=DeliveryStatus.DELIVERED)
    d2 = Delivery(id="d2", rule_id="r1", user_id="u2", comment_id="c2", event_id="e2", idempotency_key="k2", message="m", status=DeliveryStatus.ACCEPTED)
    d3 = Delivery(id="d3", rule_id="r1", user_id="u3", comment_id="c3", event_id="e3", idempotency_key="k3", message="m", status=DeliveryStatus.FAILED)
    d4 = Delivery(id="d4", rule_id="r1", user_id="u4", comment_id="c4", event_id="e4", idempotency_key="k4", message="m", status=DeliveryStatus.PENDING)
    d5 = Delivery(id="d5", rule_id="r1", user_id="u5", comment_id="c5", event_id="e5", idempotency_key="k5", message="m", status=DeliveryStatus.RETRY_WAIT)

    b1 = BlockedDuplicate(id="b1", event_id="e6", comment_id="c6", rule_id="r1", user_id="u1", blocked_reason="RULE_USER_ALREADY_EXISTS")

    db_session.add_all([d1, d2, d3, d4, d5, b1])
    await db_session.commit()

    res = await async_client.get("/stats")
    assert res.status_code == 200
    stats = res.json()

    assert stats["sent"] == 2      # d1 (DELIVERED) + d2 (ACCEPTED)
    assert stats["failed"] == 1    # d3 (FAILED)
    assert stats["queued"] == 2    # d4 (PENDING) + d5 (RETRY_WAIT)
    assert stats["duplicates_blocked"] == 1
