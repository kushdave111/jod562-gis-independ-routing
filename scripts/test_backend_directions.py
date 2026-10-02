import asyncio
import hashlib
import json

import httpx
import redis.asyncio as aioredis

from jod562_gis_backend.core.config import get_settings

TEST_KEY = "test_gujarat_api_key_123"


async def test_backend():
    settings = get_settings()
    key_hash = hashlib.sha256(TEST_KEY.encode()).hexdigest()

    # Seed test API key in Redis
    r = aioredis.from_url(settings.REDIS_URL)
    ctx_data = {
        "key_id": "test_id",
        "org_id": "test_org",
        "tenant_id": "test_tenant",
        "is_revoked": False,
        "monthly_quota": 100000,
        "monthly_usage": 0,
    }
    await r.set(f"apikey:{key_hash}", json.dumps(ctx_data), ex=300)

    try:
        headers = {"X-API-Key": TEST_KEY}
        async with httpx.AsyncClient(timeout=15.0) as client:
            print("=" * 60)
            print("TESTING BACKEND ROUTING (/v1/route/directions)")
            print("=" * 60)
            # 1. Ahmedabad route in Gujarat
            payload_gj = {
                "origin": {"latitude": 23.0225, "longitude": 72.5714},
                "destination": {"latitude": 23.0300, "longitude": 72.5800},
                "profile": "car",
            }
            res_gj = await client.post(
                "http://localhost:8000/v1/route/directions",
                headers=headers,
                json=payload_gj,
            )
            print("Backend Directions (Gujarat - Ahmedabad): HTTP", res_gj.status_code)
            if res_gj.status_code == 200:
                gj_json = res_gj.json()
                data = gj_json.get("data", {})
                routes = data.get("routes", [])
                if routes:
                    r0 = routes[0]
                    print(
                        f"  [PASS] Route computed: Distance={r0.get('distance_meters'):.1f}m, Duration={r0.get('duration_seconds'):.1f}s"
                    )
                    print(
                        f"  [PASS] Geometry polyline present: {bool(r0.get('geometry'))}"
                    )
                else:
                    print("  [INFO] Data:", data)
            else:
                print("  Error:", res_gj.text)

            # 2. Delhi route outside Gujarat
            payload_delhi = {
                "origin": {"latitude": 28.6139, "longitude": 77.2090},
                "destination": {"latitude": 28.6129, "longitude": 77.2295},
                "profile": "car",
            }
            res_delhi = await client.post(
                "http://localhost:8000/v1/route/directions",
                headers=headers,
                json=payload_delhi,
            )
            print(
                "Backend Directions (Non-Gujarat - Delhi): HTTP", res_delhi.status_code
            )
            if res_delhi.status_code != 200:
                print(
                    f"  [PASS] Non-Gujarat coordinates rejected: {res_delhi.json().get('error')}"
                )
            else:
                delhi_json = res_delhi.json()
                # Check if distance was 0 or snapped 600km away
                print(
                    "  Response:",
                    delhi_json.get("data", {})
                    .get("routes", [{}])[0]
                    .get("distance_meters"),
                )
    finally:
        await r.delete(f"apikey:{key_hash}")
        await r.aclose()


if __name__ == "__main__":
    asyncio.run(test_backend())
