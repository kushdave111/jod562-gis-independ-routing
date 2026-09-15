import asyncio
import hashlib
import uuid

import orjson
from sqlalchemy import insert

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal
from jod562_gis_backend.models.api_key import ApiKey

RAW_KEY = "jod_live_test_key_12345"


async def main() -> None:
    key_hash = hashlib.sha256(RAW_KEY.encode()).hexdigest()
    key_id = str(uuid.uuid4())

    async with AsyncSessionLocal() as session:
        await session.execute(
            insert(ApiKey).values(
                id=key_id,
                key_hash=key_hash,
                org_id="org_demo",
                org_name="Demo Organization",
                tenant_id="tenant_demo",
                is_revoked=False,
                monthly_quota=100_000,
                monthly_usage=0,
            )
        )
        await session.commit()

    redis = get_redis_client()
    await redis.set(
        f"apikey:{key_hash}",
        orjson.dumps(
            {
                "key_id": key_id,
                "org_id": "org_demo",
                "tenant_id": "tenant_demo",
                "is_revoked": False,
                "monthly_quota": 100_000,
                "monthly_usage": 0,
            }
        ),
    )

    print(f"Seeded API key. Use this header:\nX-API-Key: {RAW_KEY}")


if __name__ == "__main__":
    asyncio.run(main())
