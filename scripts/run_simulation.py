import os
import sys

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import time
import json
import asyncio
import httpx
from app.config import settings

def print_banner(text: str):
    print("\n" + "=" * 60)
    print(f" {text}")
    print("=" * 60)

async def run_simulation_and_validate(app_url: str):
    print_banner("PSEUDOGRAM 500-EVENT SIMULATION & TRUTH VALIDATION")
    print(f"Target Application URL: {app_url}")
    print(f"PseudoGram API URL:     {settings.PSEUDOGRAM_BASE_URL}")
    print(f"API Key Configured:     {'Yes' if settings.PSEUDOGRAM_API_KEY else 'No'}")

    if not settings.PSEUDOGRAM_API_KEY or settings.PSEUDOGRAM_API_KEY == "test_api_key":
        print("\n[WARNING] PSEUDOGRAM_API_KEY environment variable is not set to a real key!")
        print("Set PSEUDOGRAM_API_KEY before running against the live onrender.com API.")
        return

    headers = {
        "Content-Type": "application/json",
        "X-API-Key": settings.PSEUDOGRAM_API_KEY
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        # 1. Create a rule on our application
        print("\n1. Registering Rule on Application...")
        rule_payload = {
            "keyword": "PRICE",
            "dm_message": "Here is our official price list: Plan A $10, Plan B $20."
        }
        try:
            rule_resp = await client.post(f"{app_url}/rules", json=rule_payload)
            rule_resp.raise_for_status()
            rule_data = rule_resp.json()
            print(f"   [SUCCESS] Rule Created: ID={rule_data['rule_id']}, Keyword='{rule_data['keyword']}'")
        except Exception as exc:
            print(f"   [ERROR] Failed to create rule: {str(exc)}")
            return

        # 2. Trigger 500-Event Simulation
        print("\n2. Triggering 500-Event Webhook Burst (Duration: 10s)...")
        sim_url = f"{settings.PSEUDOGRAM_BASE_URL}/v1/simulate/start"
        sim_payload = {
            "webhook_url": f"{app_url}/webhook",
            "count": 500,
            "duration_seconds": 10
        }
        try:
            sim_resp = await client.post(sim_url, json=sim_payload, headers=headers)
            sim_resp.raise_for_status()
            sim_data = sim_resp.json()
            run_id = sim_data.get("run_id")
            print(f"   [SUCCESS] Simulation Started! Run ID: {run_id}")
        except Exception as exc:
            print(f"   [ERROR] Failed to trigger simulation: {str(exc)}")
            return

        # 3. Wait for background processing and retries
        print("\n3. Waiting for Background Workers to Process & Reconcile Jobs...")
        poll_seconds = 120
        start_time = time.time()
        
        while time.time() - start_time < poll_seconds:
            try:
                stats_resp = await client.get(f"{app_url}/stats")
                stats = stats_resp.json()
                print(f"   [STATUS] Sent: {stats['sent']} | Failed: {stats['failed']} | Queued: {stats['queued']} | Duplicates Blocked: {stats['duplicates_blocked']}")
                if stats['queued'] == 0 and (stats['sent'] + stats['failed']) > 0:
                    print("   [INFO] All jobs processed (Queued == 0).")
                    break
            except Exception as exc:
                print(f"   [WARN] Stats poll failed: {str(exc)}")
            await asyncio.sleep(5)

        # 4. Retrieve Server-Side Truth
        print("\n4. Fetching Server-Side Truth from Simulator...")
        truth_url = f"{settings.PSEUDOGRAM_BASE_URL}/v1/simulate/{run_id}/truth"
        try:
            truth_resp = await client.get(truth_url, headers=headers)
            truth_resp.raise_for_status()
            truth_data = truth_resp.json()
            print(f"   [SUCCESS] Server-Side Truth Retrieved! Total Events Sent: {len(truth_data.get('events', []))}")
        except Exception as exc:
            print(f"   [ERROR] Failed to retrieve server-side truth: {str(exc)}")
            truth_data = {}

        # 5. Diagnostic Comparison & Audit
        print_banner("DIAGNOSTIC TRUTH AUDIT COMPARISON")
        stats_resp = await client.get(f"{app_url}/stats")
        actual_stats = stats_resp.json()

        print(f"EXPECTED vs ACTUAL COMPARISON:")
        print(f"  - Actual Sent:               {actual_stats['sent']}")
        print(f"  - Actual Permanently Failed: {actual_stats['failed']}")
        print(f"  - Actual Queued (Remaining): {actual_stats['queued']}")
        print(f"  - Actual Duplicates Blocked: {actual_stats['duplicates_blocked']}")
        print("-" * 60)

        # Audit events breakdown from truth data
        events = truth_data.get("events", [])
        seen_user_rules = set()
        expected_deliveries = 0
        expected_duplicates = 0

        for evt in events:
            if evt.get("event_type") == "comment.created":
                data = evt.get("data", {})
                text = data.get("text", "")
                user_id = data.get("from", {}).get("user_id") if isinstance(data.get("from"), dict) else None
                if text and "PRICE" in text.upper() and user_id:
                    key = (rule_data['rule_id'], user_id)
                    if key in seen_user_rules:
                        expected_duplicates += 1
                    else:
                        seen_user_rules.add(key)
                        expected_deliveries += 1

        print(f"SIMULATOR TRUTH COMPUTATION:")
        print(f"  - Unique Expected Logical DMs: {expected_deliveries}")
        print(f"  - Expected Blocked Duplicates:  {expected_duplicates}")

        # Verification checks
        missing = max(0, expected_deliveries - (actual_stats['sent'] + actual_stats['failed'] + actual_stats['queued']))
        extra = max(0, (actual_stats['sent'] + actual_stats['failed'] + actual_stats['queued']) - expected_deliveries)

        print("\nFINAL AUDIT RESULTS:")
        print(f"  - MISSING DMs:                {missing}")
        print(f"  - EXTRA / DUPLICATE DMs:      {extra}")
        print(f"  - UNPROCESSED QUEUED DMs:     {actual_stats['queued']}")

        if missing == 0 and extra == 0 and actual_stats['queued'] == 0:
            print("\n[PASSED] SYSTEM VERIFICATION SUCCESSFUL! ZERO DISCREPANCIES DETECTED.")
        else:
            print(f"\n[WARNING] DISCREPANCIES FOUND: Missing={missing}, Extra={extra}")

if __name__ == "__main__":
    app_url = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
    asyncio.run(run_simulation_and_validate(app_url))
