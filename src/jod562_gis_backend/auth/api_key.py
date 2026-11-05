import hashlib
import logging
from datetime import UTC, datetime
from typing import Any

import orjson
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import InvalidAPIKeyError, QuotaExceededError
from jod562_gis_backend.models.api_key import ApiKey

logger = logging.getLogger(__name__)


class ApiKeyContext(BaseModel):
    key_id: str
    app_key_id: str | None = None
    enterprise_id: str | None = None
    org_id: str
    tenant_id: str
    is_revoked: bool = False
    is_platform_key: bool = False
    monthly_quota: int = 100_000
    monthly_usage: int = 0
    status: str = "active"
    key_type: str = "publishable"
    environment: str = "live"
    scopes: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None
    allowed_web_origins: list[str] = Field(default_factory=list)
    allowed_android_apps: list[Any] = Field(default_factory=list)
    allowed_ios_bundle_ids: list[str] = Field(default_factory=list)

    @property
    def quota_exceeded(self) -> bool:
        return self.monthly_usage >= self.monthly_quota

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        now = datetime.now(UTC)
        exp = (
            self.expires_at
            if self.expires_at.tzinfo
            else self.expires_at.replace(tzinfo=UTC)
        )
        return now > exp


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.strip().encode()).hexdigest()


def normalize_environment_tier(env_str: str | None) -> str:
    """Normalize environment string to standard tiers: prod, stg, or local."""
    if not env_str:
        return "local"
    env_lower = env_str.strip().lower()
    if env_lower in ("production", "prod", "live"):
        return "prod"
    if env_lower in ("staging", "stg", "stage"):
        return "stg"
    return "local"


def is_environment_compatible(key_env: str | None, server_env: str) -> bool:
    """Validate that API key environment tier matches server deployment tier."""
    server_tier = normalize_environment_tier(server_env)
    key_tier = normalize_environment_tier(key_env)

    # In production, ONLY prod/live keys are allowed
    if server_tier == "prod":
        return key_tier == "prod"

    # In staging, test/stg or local keys are allowed, prod keys are blocked
    if server_tier == "stg":
        return key_tier in ("stg", "local")

    # In local, local/test/stg keys are allowed
    return True


def check_is_platform_key(
    raw_key: str,
    key_id: str | None = None,
    app_key_id: str | None = None,
    key_type: str | None = None,
) -> bool:
    """Detect whether this API key is a First-Party Platform Key."""
    if raw_key in settings.PLATFORM_API_KEYS:
        return True
    if key_type in ("platform", "internal"):
        return True
    if app_key_id in ("jod-platform", "jod-portal", "jod-driver-app"):
        return True
    if not settings.is_production and key_id == "dev_api_key":
        return True
    return False


async def verify_api_key(
    redis: Redis, raw_key: str, db: AsyncSession | None = None
) -> ApiKeyContext:
    stripped_key = raw_key.strip()
    key_hash = hash_api_key(stripped_key)

    # 1. Try fetching from Redis cache
    cached: str | bytes | None = None
    try:
        cached = await redis.get(f"apikey:{key_hash}") or await redis.get(
            f"api_key:{key_hash}"
        )
    except RedisError as e:
        logger.warning("Redis cache error during API key verification: %s", e)

    if cached is not None and isinstance(cached, (str, bytes, bytearray)):
        try:
            ctx = ApiKeyContext.model_validate(orjson.loads(cached))
            if not is_environment_compatible(ctx.environment, settings.ENVIRONMENT):
                raise InvalidAPIKeyError(
                    f"API key environment ('{ctx.environment}') is incompatible with server environment ('{settings.ENVIRONMENT}')."
                )
            if ctx.is_revoked:
                raise InvalidAPIKeyError("API key is revoked.")
            if ctx.status != "active":
                raise InvalidAPIKeyError(f"API key is {ctx.status}.")
            if ctx.is_expired:
                raise InvalidAPIKeyError("API key has expired.")
            if ctx.quota_exceeded:
                raise QuotaExceededError()
            if not ctx.is_platform_key:
                ctx.is_platform_key = check_is_platform_key(
                    raw_key=stripped_key,
                    key_id=ctx.key_id,
                    app_key_id=ctx.app_key_id,
                    key_type=ctx.key_type,
                )
            return ctx
        except (orjson.JSONDecodeError, ValueError) as err:
            logger.debug("Failed parsing cached API key JSON: %s", err)

    # 2. Fall back to PostgreSQL database if cache missed or Redis is unavailable
    if db is not None:
        stmt = select(ApiKey).where(ApiKey.key_hash == key_hash)
        result = await db.execute(stmt)
        record = result.scalar_one_or_none()
        if record is not None:
            if not is_environment_compatible(record.environment, settings.ENVIRONMENT):
                raise InvalidAPIKeyError(
                    f"API key environment ('{record.environment}') is incompatible with server environment ('{settings.ENVIRONMENT}')."
                )
            if record.is_revoked:
                raise InvalidAPIKeyError("API key is revoked.")
            if record.status != "active":
                raise InvalidAPIKeyError(f"API key is {record.status}.")
            now = datetime.now(UTC)
            if record.expires_at is not None:
                exp = (
                    record.expires_at
                    if record.expires_at.tzinfo
                    else record.expires_at.replace(tzinfo=UTC)
                )
                if now > exp:
                    raise InvalidAPIKeyError("API key has expired.")
            if record.monthly_usage >= record.monthly_quota:
                raise QuotaExceededError()

            is_plat = check_is_platform_key(
                raw_key=stripped_key,
                key_id=str(record.id),
                app_key_id=record.app_key_id,
                key_type=record.key_type,
            )

            ctx = ApiKeyContext(
                key_id=str(record.id),
                app_key_id=record.app_key_id,
                enterprise_id=record.enterprise_id,
                org_id=record.org_id,
                tenant_id=record.tenant_id,
                is_revoked=record.is_revoked,
                is_platform_key=is_plat,
                monthly_quota=record.monthly_quota,
                monthly_usage=record.monthly_usage,
                status=record.status,
                key_type=record.key_type,
                environment=record.environment,
                scopes=record.scopes or [],
                expires_at=record.expires_at,
                allowed_web_origins=record.allowed_web_origins or [],
                allowed_android_apps=record.allowed_android_apps or [],
                allowed_ios_bundle_ids=record.allowed_ios_bundle_ids or [],
            )

            # Populate Redis cache (best-effort)
            try:
                await redis.set(
                    f"apikey:{key_hash}",
                    orjson.dumps(ctx.model_dump(mode="json")),
                    ex=3600,
                )
            except RedisError as e:
                logger.warning("Failed to populate Redis cache for API key: %s", e)

            return ctx

    # 3. Check PLATFORM_API_KEYS
    if stripped_key in settings.PLATFORM_API_KEYS:
        return ApiKeyContext(
            key_id="dev_api_key",
            enterprise_id="org_dev",
            org_id="org_dev",
            tenant_id="tenant_dev",
            is_revoked=False,
            is_platform_key=True,
            status="active",
            key_type="platform",
            environment=settings.ENVIRONMENT,
            monthly_quota=1_000_000_000,
            monthly_usage=0,
        )

    raise InvalidAPIKeyError()
