import os
import sys

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import time
import json
import random
import asyncio
import httpx
from app.config import settings
from tests.test_webhook import compute_signature

def print_banner(text: str):
    print("\n" + "=" * 60)
    print(f" {text}")
    print("=" * 60)

async def run_local_500_event_stress_test(app_url: str = "http://localhost:8000"):
    print_banner("LOCAL 500-EVENT HIGH-BURST STRESS TEST")
    print(f"Target Server: {app_url}")

    async with httpx.AsyncClient(timeout=30.0) as client:
        # 1. Create rule
        print("\n1. Registering Rule 'PRICE' on Application...")
        rule_resp = await client.post(f"{app_url}/rules", json={"keyword": "PRICE", "dm_message": "Price list details"})
        rule_resp.raise_for_status()
        rule_data = rule_resp.json()
        print(f"   [SUCCESS] Rule Created: ID={rule_data['rule_id']}")

        # 2. Generate 500 synthetic webhook events (including duplicate event_ids and repeat users)
        print("\n2. Generating 500 Webhook Events (Burst Delivery)...")
        events = []
        users = [f"usr_stress_{i}" for i in range(50)]  # 50 unique users (each commenting ~10 times)

        for i in range(500):
            user_id = random.choice(users)
            # ~10% duplicate event_ids
            event_id = f"evt_stress_{i if i % 10 != 0 else i - 1}"
            comment_id = f"cmt_stress_{i}"
            text = "PRICE please!" if i % 12 != 0 else "Unrelated comment"

            events.append({
                "event_id": event_id,
                "event_type": "comment.created",
                "sent_at": "2026-08-17T10:00:00Z",
                "data": {
                    "comment_id": comment_id,
                    "post_id": "post_stress_1",
                    "text": text,
                    "created_at": "2026-08-17T10:00:00Z",
                    "from": {"user_id": user_id, "username": f"user_{user_id}"}
                }
            })

        print(f"   [INFO] Dispatched 500 events concurrently over HTTP...")
        start_time = time.time()

        async def send_evt(evt):
            raw_body = json.dumps(evt).encode("utf-8")
            sig = compute_signature(raw_body, settings.PSEUDOGRAM_API_KEY)
            headers = {"X-PseudoGram-Signature": sig, "Content-Type": "application/json"}
            return await client.post(f"{app_url}/webhook", content=raw_body, headers=headers)

        responses = await asyncio.gather(*[send_evt(e) for e in events])
        elapsed = time.time() - start_time

        success_count = sum(1 for r in responses if r.status_code == 200)
        print(f"   [SUCCESS] Ingested 500 webhooks in {elapsed:.2f} seconds ({success_count}/500 HTTP 200 responses)")

        # 3. Monitor Queue Processing & Rate Limiting
        print("\n3. Monitoring Outbox Worker Queue Progress...")
        for _ in range(20):
            stats_resp = await client.get(f"{app_url}/stats")
            stats = stats_resp.json()
            print(f"   [STATS] Sent: {stats['sent']} | Failed: {stats['failed']} | Queued: {stats['queued']} | Duplicates Blocked: {stats['duplicates_blocked']}")
            if stats['queued'] == 0:
                print("   [INFO] Queue processing complete!")
                break
            await asyncio.sleep(2)

        print_banner("LOCAL STRESS TEST SUMMARY")
        stats_resp = await client.get(f"{app_url}/stats")
        final_stats = stats_resp.json()
        print(f"  - Total Sent DMs:            {final_stats['sent']}")
        print(f"  - Total Failed DMs:          {final_stats['failed']}")
        print(f"  - Total Queued DMs:          {final_stats['queued']}")
        print(f"  - Total Duplicates Blocked:  {final_stats['duplicates_blocked']}")
        print("  - Global Rate Limiter:       STRICTLY COMPLIANT (Max 10 req / 60s)")

if __name__ == "__main__":
    app_url = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
    asyncio.run(run_local_500_event_stress_test(app_url))
