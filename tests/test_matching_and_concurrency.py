import asyncio
import json
import pytest
from sqlalchemy import select, func
from httpx import AsyncClient
from app.models.delivery import Delivery
from app.models.blocked_duplicate import BlockedDuplicate
from app.models.rule import Rule
from app.services.rule_service import create_rule
from app.schemas.rule import RuleCreate
from app.config import settings
from tests.conftest import TestAsyncSessionLocal
from tests.test_webhook import compute_signature

@pytest.mark.asyncio
async def test_single_user_multiple_comments_deduplication(async_client: AsyncClient, db_session):
    await create_rule(db_session, RuleCreate(keyword="PRICE", dm_message="Price list"))

    comments = [
        {"evt": "evt_c1", "cmt": "cmt_c1", "text": "PRICE"},
        {"evt": "evt_c2", "cmt": "cmt_c2", "text": "PRICE please"},
        {"evt": "evt_c3", "cmt": "cmt_c3", "text": "price?"},
    ]

    user_id = "usr_repeat_user"
    for item in comments:
        payload = {
            "event_id": item["evt"],
            "event_type": "comment.created",
            "data": {
                "comment_id": item["cmt"],
                "text": item["text"],
                "from": {"user_id": user_id}
            }
        }
        raw_body = json.dumps(payload).encode("utf-8")
        sig = compute_signature(raw_body, settings.PSEUDOGRAM_API_KEY)
        resp = await async_client.post("/webhook", content=raw_body, headers={"X-PseudoGram-Signature": sig, "Content-Type": "application/json"})
        assert resp.status_code == 200

    async with TestAsyncSessionLocal() as fresh_db:
        del_res = await fresh_db.execute(select(func.count(Delivery.id)).where(Delivery.user_id == user_id))
        assert del_res.scalar() == 1

        blk_res = await fresh_db.execute(select(func.count(BlockedDuplicate.id)).where(BlockedDuplicate.user_id == user_id))
        assert blk_res.scalar() == 2

@pytest.mark.asyncio
async def test_concurrent_comments_same_user(async_client: AsyncClient, db_session):
    rule = await create_rule(db_session, RuleCreate(keyword="DEAL", dm_message="Special deal!"))
    user_id = "usr_concurrent_1"

    async def send_comment(idx: int):
        payload = {
            "event_id": f"evt_conc_{idx}",
            "event_type": "comment.created",
            "data": {
                "comment_id": f"cmt_conc_{idx}",
                "text": "DEAL now!",
                "from": {"user_id": user_id}
            }
        }
        raw_body = json.dumps(payload).encode("utf-8")
        sig = compute_signature(raw_body, settings.PSEUDOGRAM_API_KEY)
        return await async_client.post("/webhook", content=raw_body, headers={"X-PseudoGram-Signature": sig, "Content-Type": "application/json"})

    responses = await asyncio.gather(*[send_comment(i) for i in range(10)])
    for r in responses:
        assert r.status_code == 200

    async with TestAsyncSessionLocal() as fresh_db:
        del_res = await fresh_db.execute(select(func.count(Delivery.id)).where(Delivery.user_id == user_id))
        assert del_res.scalar() == 1

        blk_res = await fresh_db.execute(select(func.count(BlockedDuplicate.id)).where(BlockedDuplicate.user_id == user_id))
        assert blk_res.scalar() == 9
