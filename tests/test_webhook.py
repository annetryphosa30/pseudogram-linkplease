import hmac
import hashlib
import json
import pytest
from httpx import AsyncClient
from app.config import settings

def compute_signature(payload_bytes: bytes, key: str) -> str:
    digest = hmac.new(key.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"

@pytest.mark.asyncio
async def test_webhook_signature_verification(async_client: AsyncClient):
    payload = {
        "event_id": "evt_test_sig_1",
        "event_type": "comment.created",
        "data": {
            "comment_id": "cmt_1",
            "text": "Hello",
            "from": {"user_id": "usr_1"}
        }
    }
    raw_body = json.dumps(payload).encode("utf-8")
    valid_sig = compute_signature(raw_body, settings.PSEUDOGRAM_API_KEY)

    # 1. Invalid signature -> 401
    resp_invalid = await async_client.post(
        "/webhook",
        content=raw_body,
        headers={"X-PseudoGram-Signature": "sha256=invalid_digest", "Content-Type": "application/json"}
    )
    assert resp_invalid.status_code == 401

    # 2. Valid signature -> 200
    resp_valid = await async_client.post(
        "/webhook",
        content=raw_body,
        headers={"X-PseudoGram-Signature": valid_sig, "Content-Type": "application/json"}
    )
    assert resp_valid.status_code == 200

@pytest.mark.asyncio
async def test_webhook_event_deduplication(async_client: AsyncClient):
    payload = {
        "event_id": "evt_duplicate_123",
        "event_type": "comment.created",
        "data": {
            "comment_id": "cmt_dup_1",
            "text": "PRICE please",
            "from": {"user_id": "usr_dup_1"}
        }
    }
    raw_body = json.dumps(payload).encode("utf-8")
    sig = compute_signature(raw_body, settings.PSEUDOGRAM_API_KEY)

    # First delivery
    resp1 = await async_client.post("/webhook", content=raw_body, headers={"X-PseudoGram-Signature": sig, "Content-Type": "application/json"})
    assert resp1.status_code == 200
    assert resp1.json()["detail"] == "Event accepted"

    # Immediate second delivery (duplicate event_id)
    resp2 = await async_client.post("/webhook", content=raw_body, headers={"X-PseudoGram-Signature": sig, "Content-Type": "application/json"})
    assert resp2.status_code == 200
    assert resp2.json()["detail"] == "Duplicate event skipped"
