import logging
from typing import Annotated

import orjson
from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy import select

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.auth.api_key import ApiKeyContext
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import (
    InsufficientPermissionsError,
)
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.db.tenant import ensure_org_schema
from jod562_gis_backend.models.api_key import ApiKey

logger = logging.getLogger(__name__)

router = APIRouter()


class ApiKeySyncRequest(BaseModel):
    key_hash: str = Field(
        ..., min_length=64, max_length=64, description="SHA-256 hash of API key"
    )
    org_id: str = Field(..., description="Organization identifier")
    org_name: str = Field(..., description="Human-readable organization name")
    tenant_id: str = Field(..., description="Tenant isolation boundary ID")
    monthly_quota: int = Field(default=100_000, ge=0)
    monthly_usage: int = Field(default=0, ge=0)
    is_revoked: bool = Field(default=False)
    provision_schema: bool = Field(
        default=True,
        description="Automatically provision PostgreSQL tenant schema and fleet tables",
    )


def verify_internal_secret(
    x_internal_secret: Annotated[str | None, Header(alias="X-Internal-Secret")] = None,
) -> None:
    """Validate internal service secret for service-to-service replication calls."""
    if not x_internal_secret or x_internal_secret != settings.INTERNAL_SERVICE_SECRET:
        raise InsufficientPermissionsError(
            "Invalid or missing 'X-Internal-Secret' header"
        )


@router.post(
    "/api-keys",
    summary="Replicate or sync API key hash metadata into GIS replica",
    dependencies=[Depends(verify_internal_secret)],
)
async def sync_api_key(
    request: Request,
    payload: ApiKeySyncRequest,
    db: DbSessionDep,
    redis: RedisDep,
) -> dict:
    """Idempotently upsert an API key hash record in PostgreSQL and refresh Redis replica.

    Called by the Application Backend upon key creation, quota adjustment, or revocation.
    """

    # 1. Upsert into PostgreSQL api_keys table
    stmt = select(ApiKey).where(ApiKey.key_hash == payload.key_hash)
    result = await db.execute(stmt)
    record = result.scalar_one_or_none()

    attrs = payload.model_dump(exclude={"provision_schema"})
    if record is None:
        record = ApiKey(**attrs)
        db.add(record)
    else:
        for k, v in attrs.items():
            setattr(record, k, v)

    await db.commit()
    try:
        await db.refresh(record)
    except Exception as e:  # noqa: BLE001
        logger.debug("Database refresh skipped: %s", e)

    # 2. Synchronize Redis cache (zero-delay replication / instant invalidation)
    redis_key = f"apikey:{payload.key_hash}"
    try:
        if payload.is_revoked:
            await redis.delete(redis_key, f"api_key:{payload.key_hash}")
            logger.info(
                "Evicted revoked API key hash %s from Redis", payload.key_hash[:12]
            )
        else:
            ctx = ApiKeyContext(
                key_id=str(record.id),
                org_id=record.org_id,
                tenant_id=record.tenant_id,
                is_revoked=record.is_revoked,
                monthly_quota=record.monthly_quota,
                monthly_usage=record.monthly_usage,
            )
            await redis.set(redis_key, orjson.dumps(ctx.model_dump()), ex=86400)
            logger.info("Cached active API key hash %s in Redis", payload.key_hash[:12])
    except RedisError as e:
        logger.warning(
            "Redis sync error for API key hash %s: %s", payload.key_hash[:12], e
        )

    # 3. Best-effort proactive schema & fleet table provisioning
    schema_name: str | None = None
    schema_provisioned: bool = False
    if not payload.is_revoked and payload.provision_schema and payload.org_id:
        try:
            schema_name = await ensure_org_schema(db, payload.org_id)
            schema_provisioned = True
            logger.info(
                "Proactively provisioned schema '%s' for org %s",
                schema_name,
                payload.org_id,
            )
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Failed to auto-provision schema for org %s: %s", payload.org_id, e
            )

    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "status": "synced",
            "key_id": str(record.id),
            "key_hash": record.key_hash,
            "org_id": record.org_id,
            "tenant_id": record.tenant_id,
            "is_revoked": record.is_revoked,
            "monthly_quota": record.monthly_quota,
            "schema_name": schema_name,
            "schema_provisioned": schema_provisioned,
        },
        request_id=request_id,
    ).model_dump()
