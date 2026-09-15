import hashlib
import logging

import orjson
from pydantic import BaseModel
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.exceptions import InvalidAPIKeyError, QuotaExceededError
from jod562_gis_backend.models.api_key import ApiKey

logger = logging.getLogger(__name__)


class ApiKeyContext(BaseModel):
    key_id: str
    org_id: str
    tenant_id: str
    is_revoked: bool
    monthly_quota: int = 100_000
    monthly_usage: int = 0

    @property
    def quota_exceeded(self) -> bool:
        return self.monthly_usage >= self.monthly_quota


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


async def verify_api_key(
    redis: Redis, raw_key: str, db: AsyncSession | None = None
) -> ApiKeyContext:
    key_hash = hash_api_key(raw_key)

    # 1. Try fetching from Redis cache
    cached: str | bytes | None = None
    try:
        cached = await redis.get(f"apikey:{key_hash}") or await redis.get(
            f"api_key:{key_hash}"
        )
    except RedisError as e:
        logger.warning("Redis cache error during API key verification: %s", e)

    if cached is not None:
        ctx = ApiKeyContext.model_validate(orjson.loads(cached))
        if ctx.is_revoked:
            raise InvalidAPIKeyError("API key is revoked.")
        if ctx.quota_exceeded:
            raise QuotaExceededError()
        return ctx

    # 2. Fall back to PostgreSQL database if cache missed or Redis is unavailable
    if db is not None:
        stmt = select(ApiKey).where(ApiKey.key_hash == key_hash)
        result = await db.execute(stmt)
        record = result.scalar_one_or_none()
        if record is not None:
            if record.is_revoked:
                raise InvalidAPIKeyError("API key is revoked.")
            if record.monthly_usage >= record.monthly_quota:
                raise QuotaExceededError()

            ctx = ApiKeyContext(
                key_id=str(record.id),
                org_id=record.org_id,
                tenant_id=record.tenant_id,
                is_revoked=record.is_revoked,
                monthly_quota=record.monthly_quota,
                monthly_usage=record.monthly_usage,
            )

            # Populate Redis cache (best-effort)
            try:
                await redis.set(
                    f"apikey:{key_hash}",
                    orjson.dumps(ctx.model_dump()),
                    ex=3600,
                )
            except RedisError as e:
                logger.warning("Failed to populate Redis cache for API key: %s", e)

            return ctx

    raise InvalidAPIKeyError()
