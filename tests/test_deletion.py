import json
import pytest
from sqlalchemy import select
from httpx import AsyncClient
from app.models.delivery import Delivery, DeliveryStatus
from app.services.rule_service import create_rule
from app.schemas.rule import RuleCreate
from app.config import settings
from tests.test_webhook import compute_signature

@pytest.mark.asyncio
async def test_comment_deleted_before_sending(async_client: AsyncClient, db_session):
    # 1. Create rule
    await create_rule(db_session, RuleCreate(keyword="DISCOUNT", dm_message="20% off"))

    # 2. Comment created
    payload_created = {
        "event_id": "evt_del_test_1",
        "event_type": "comment.created",
        "data": {
            "comment_id": "cmt_to_delete",
            "text": "DISCOUNT code please",
            "from": {"user_id": "usr_delete_1"}
        }
    }
    raw1 = json.dumps(payload_created).encode("utf-8")
    sig1 = compute_signature(raw1, settings.PSEUDOGRAM_API_KEY)
    await async_client.post("/webhook", content=raw1, headers={"X-PseudoGram-Signature": sig1, "Content-Type": "application/json"})

    # Verify delivery created in PENDING
    del_before = (await db_session.execute(select(Delivery).where(Delivery.comment_id == "cmt_to_delete"))).scalar_one()
    assert del_before.status == DeliveryStatus.PENDING

    # 3. Comment deleted event arrives
    payload_deleted = {
        "event_id": "evt_del_test_2",
        "event_type": "comment.deleted",
        "data": {
            "comment_id": "cmt_to_delete"
        }
    }
    raw2 = json.dumps(payload_deleted).encode("utf-8")
    sig2 = compute_signature(raw2, settings.PSEUDOGRAM_API_KEY)
    await async_client.post("/webhook", content=raw2, headers={"X-PseudoGram-Signature": sig2, "Content-Type": "application/json"})

    # Verify status changed to CANCELLED
    await db_session.refresh(del_before)
    assert del_before.status == DeliveryStatus.CANCELLED

@pytest.mark.asyncio
async def test_out_of_order_comment_deleted(async_client: AsyncClient, db_session):
    await create_rule(db_session, RuleCreate(keyword="SALE", dm_message="Sale items"))

    comment_id = "cmt_ooo_1"
    # 1. comment.deleted arrives FIRST
    payload_deleted = {
        "event_id": "evt_ooo_del",
        "event_type": "comment.deleted",
        "data": {"comment_id": comment_id}
    }
    raw1 = json.dumps(payload_deleted).encode("utf-8")
    sig1 = compute_signature(raw1, settings.PSEUDOGRAM_API_KEY)
    await async_client.post("/webhook", content=raw1, headers={"X-PseudoGram-Signature": sig1, "Content-Type": "application/json"})

    # 2. comment.created arrives SECOND
    payload_created = {
        "event_id": "evt_ooo_create",
        "event_type": "comment.created",
        "data": {
            "comment_id": comment_id,
            "text": "SALE info",
            "from": {"user_id": "usr_ooo_1"}
        }
    }
    raw2 = json.dumps(payload_created).encode("utf-8")
    sig2 = compute_signature(raw2, settings.PSEUDOGRAM_API_KEY)
    res = await async_client.post("/webhook", content=raw2, headers={"X-PseudoGram-Signature": sig2, "Content-Type": "application/json"})
    assert res.status_code == 200
    assert res.json()["detail"] == "Comment deleted prior to creation"

    # Verify no delivery was ever created
    del_check = (await db_session.execute(select(Delivery).where(Delivery.comment_id == comment_id))).scalar()
    assert del_check is None
