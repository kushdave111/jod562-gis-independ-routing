import asyncio
import hashlib
import uuid

import orjson
from sqlalchemy import insert
from sqlalchemy.exc import SQLAlchemyError

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal
from jod562_gis_backend.models.api_key import ApiKey

KEYS_TO_SEED = [
    ("jod_test_key_1", "org_demo", "tenant_demo", "Demo Organization"),
    ("jod_live_test_key_12345", "org_demo", "tenant_demo", "Demo Organization"),
]


async def main() -> None:
    redis = get_redis_client()
    async with AsyncSessionLocal() as session:
        for raw_key, org_id, tenant_id, org_name in KEYS_TO_SEED:
            key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
            key_id = str(uuid.uuid4())
            try:
                await session.execute(
                    insert(ApiKey).values(
                        id=key_id,
                        key_hash=key_hash,
                        org_id=org_id,
                        org_name=org_name,
                        tenant_id=tenant_id,
                        is_revoked=False,
                        monthly_quota=100_000,
                        monthly_usage=0,
                    )
                )
                await session.commit()
            except SQLAlchemyError:
                await session.rollback()

            await redis.set(
                f"apikey:{key_hash}",
                orjson.dumps(
                    {
                        "key_id": key_id,
                        "org_id": org_id,
                        "tenant_id": tenant_id,
                        "is_revoked": False,
                        "monthly_quota": 100_000,
                        "monthly_usage": 0,
                    }
                ),
            )
            print(f"Seeded API key: {raw_key}")


if __name__ == "__main__":
    asyncio.run(main())
