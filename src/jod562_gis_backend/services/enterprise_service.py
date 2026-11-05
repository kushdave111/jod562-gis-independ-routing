import logging
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.db.tenant import ensure_org_schema, sanitize_schema_name
from jod562_gis_backend.models.api_key import ApiKey
from jod562_gis_backend.models.enterprise import Enterprise
from jod562_gis_backend.models.organization import Organization
from jod562_gis_backend.schemas.internal import (
    EnterpriseCreateRequest,
    EnterpriseUpdateRequest,
    OrganizationCreateRequest,
    OrganizationUpdateRequest,
)

logger = logging.getLogger(__name__)


async def upsert_enterprise(
    db: AsyncSession, req: EnterpriseCreateRequest
) -> Enterprise:
    """Idempotently create or update an Enterprise record."""
    stmt = select(Enterprise).where(Enterprise.id == req.id)
    result = await db.execute(stmt)
    ent = result.scalar_one_or_none()

    if ent is None:
        ent = Enterprise(id=req.id, name=req.name, status=req.status)
        db.add(ent)
    else:
        ent.name = req.name
        ent.status = req.status

    await db.commit()
    try:
        await db.refresh(ent)
    except Exception as e:  # noqa: BLE001
        logger.debug("Database refresh skipped: %s", e)
    return ent


async def get_enterprise(db: AsyncSession, enterprise_id: str) -> dict[str, Any] | None:
    """Retrieve Enterprise details including organization and key counts."""
    stmt = select(Enterprise).where(Enterprise.id == enterprise_id)
    result = await db.execute(stmt)
    ent = result.scalar_one_or_none()
    if ent is None:
        return None

    org_count_stmt = select(func.count(Organization.id)).where(
        Organization.enterprise_id == enterprise_id
    )
    org_count_res = await db.execute(org_count_stmt)
    org_count = org_count_res.scalar() or 0

    key_count_stmt = select(func.count(ApiKey.id)).where(
        ApiKey.enterprise_id == enterprise_id
    )
    key_count_res = await db.execute(key_count_stmt)
    key_count = key_count_res.scalar() or 0

    return {
        "id": ent.id,
        "name": ent.name,
        "status": ent.status,
        "created_at": ent.created_at,
        "updated_at": ent.updated_at,
        "organizations_count": org_count,
        "api_keys_count": key_count,
    }


async def list_enterprises(
    db: AsyncSession,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """List enterprises with pagination and status filter."""
    base_query = select(Enterprise)
    count_query = select(func.count(Enterprise.id))

    if status:
        base_query = base_query.where(Enterprise.status == status)
        count_query = count_query.where(Enterprise.status == status)

    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0

    stmt = base_query.order_by(Enterprise.created_at.desc()).limit(limit).offset(offset)
    res = await db.execute(stmt)
    enterprises = res.scalars().all()

    items = [
        {
            "id": ent.id,
            "name": ent.name,
            "status": ent.status,
            "created_at": ent.created_at,
            "updated_at": ent.updated_at,
        }
        for ent in enterprises
    ]
    return items, total


async def update_enterprise(
    db: AsyncSession, enterprise_id: str, req: EnterpriseUpdateRequest
) -> Enterprise:
    """Update enterprise name or status."""
    stmt = select(Enterprise).where(Enterprise.id == enterprise_id)
    result = await db.execute(stmt)
    ent = result.scalar_one_or_none()
    if ent is None:
        raise NotFoundError(f"Enterprise '{enterprise_id}' not found")

    if req.name is not None:
        ent.name = req.name
    if req.status is not None:
        ent.status = req.status

    await db.commit()
    try:
        await db.refresh(ent)
    except Exception as e:  # noqa: BLE001
        logger.debug("Database refresh skipped: %s", e)
    return ent


async def deactivate_enterprise(
    db: AsyncSession,
    redis: Redis,
    enterprise_id: str,
    purge_schema: bool = False,
) -> dict[str, Any]:
    """Deactivate enterprise, suspend organizations, and invalidate API keys."""
    stmt = select(Enterprise).where(Enterprise.id == enterprise_id)
    result = await db.execute(stmt)
    ent = result.scalar_one_or_none()
    if ent is None:
        raise NotFoundError(f"Enterprise '{enterprise_id}' not found")

    ent.status = "suspended"

    # Suspend all linked organizations
    orgs_stmt = select(Organization).where(Organization.enterprise_id == enterprise_id)
    orgs_res = await db.execute(orgs_stmt)
    orgs = orgs_res.scalars().all()
    for org in orgs:
        org.status = "suspended"

    # Suspend all linked API keys and invalidate Redis
    keys_stmt = select(ApiKey).where(ApiKey.enterprise_id == enterprise_id)
    keys_res = await db.execute(keys_stmt)
    keys = keys_res.scalars().all()
    evicted_keys = 0
    for key in keys:
        key.status = "suspended"
        key.is_revoked = True
        await redis.delete(f"apikey:{key.key_hash}", f"api_key:{key.key_hash}")
        evicted_keys += 1

    purged_schemas: list[str] = []
    if purge_schema:
        for org in orgs:
            try:
                await db.execute(
                    text(f'DROP SCHEMA IF EXISTS "{org.schema_name}" CASCADE;')
                )
                purged_schemas.append(org.schema_name)
            except Exception as e:  # noqa: BLE001
                logger.warning("Error dropping schema %s: %s", org.schema_name, e)

    await db.commit()
    return {
        "enterprise_id": enterprise_id,
        "status": "suspended",
        "suspended_organizations_count": len(orgs),
        "evicted_api_keys_count": evicted_keys,
        "purged_schemas": purged_schemas,
    }


async def upsert_organization(
    db: AsyncSession,
    req: OrganizationCreateRequest,
    ensure_schema_fn: Any = None,
) -> tuple[Organization, bool]:
    """Idempotently create or update an Organization and provision schema."""
    # Ensure parent enterprise exists (auto-create if missing)
    ent_stmt = select(Enterprise).where(Enterprise.id == req.enterprise_id)
    ent_res = await db.execute(ent_stmt)
    if ent_res.scalar_one_or_none() is None:
        parent_ent = Enterprise(id=req.enterprise_id, name=req.name, status="active")
        db.add(parent_ent)
        await db.flush()

    schema_name = sanitize_schema_name(req.id)

    stmt = select(Organization).where(Organization.id == req.id)
    result = await db.execute(stmt)
    org = result.scalar_one_or_none()

    if org is None:
        org = Organization(
            id=req.id,
            enterprise_id=req.enterprise_id,
            name=req.name,
            status=req.status,
            schema_name=schema_name,
        )
        db.add(org)
    else:
        org.enterprise_id = req.enterprise_id
        org.name = req.name
        org.status = req.status
        org.schema_name = schema_name

    await db.commit()
    try:
        await db.refresh(org)
    except Exception as e:  # noqa: BLE001
        logger.debug("Database refresh skipped: %s", e)

    schema_provisioned = False
    if req.provision_schema and req.status == "active":
        try:
            fn = ensure_schema_fn or ensure_org_schema
            await fn(db, req.id, force_sync=True)
            schema_provisioned = True
            logger.info("Provisioned schema '%s' for org %s", schema_name, req.id)
        except Exception as e:  # noqa: BLE001
            logger.warning("Failed to provision schema for org %s: %s", req.id, e)

    return org, schema_provisioned


async def get_organization(db: AsyncSession, org_id: str) -> dict[str, Any] | None:
    """Retrieve Organization details and key count."""
    stmt = (
        select(Organization)
        .options(selectinload(Organization.enterprise))
        .where(Organization.id == org_id)
    )
    result = await db.execute(stmt)
    org = result.scalar_one_or_none()
    if org is None:
        return None

    key_count_stmt = select(func.count(ApiKey.id)).where(ApiKey.org_id == org_id)
    key_count_res = await db.execute(key_count_stmt)
    key_count = key_count_res.scalar() or 0

    return {
        "id": org.id,
        "enterprise_id": org.enterprise_id,
        "name": org.name,
        "status": org.status,
        "schema_name": org.schema_name,
        "created_at": org.created_at,
        "updated_at": org.updated_at,
        "api_keys_count": key_count,
    }


async def list_organizations(
    db: AsyncSession,
    enterprise_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """List organizations with optional enterprise and status filters."""
    base_query = select(Organization)
    count_query = select(func.count(Organization.id))

    if enterprise_id:
        base_query = base_query.where(Organization.enterprise_id == enterprise_id)
        count_query = count_query.where(Organization.enterprise_id == enterprise_id)
    if status:
        base_query = base_query.where(Organization.status == status)
        count_query = count_query.where(Organization.status == status)

    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0

    stmt = (
        base_query.options(selectinload(Organization.enterprise))
        .order_by(Organization.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    res = await db.execute(stmt)
    orgs = res.scalars().all()

    items = [
        {
            "id": org.id,
            "enterprise_id": org.enterprise_id,
            "name": org.name,
            "status": org.status,
            "schema_name": org.schema_name,
            "created_at": org.created_at,
            "updated_at": org.updated_at,
        }
        for org in orgs
    ]
    return items, total


async def update_organization(
    db: AsyncSession, org_id: str, req: OrganizationUpdateRequest
) -> Organization:
    """Update organization name or status."""
    stmt = select(Organization).where(Organization.id == org_id)
    result = await db.execute(stmt)
    org = result.scalar_one_or_none()
    if org is None:
        raise NotFoundError(f"Organization '{org_id}' not found")

    if req.name is not None:
        org.name = req.name
    if req.status is not None:
        org.status = req.status

    await db.commit()
    try:
        await db.refresh(org)
    except Exception as e:  # noqa: BLE001
        logger.debug("Database refresh skipped: %s", e)
    return org


async def deactivate_organization(
    db: AsyncSession,
    redis: Redis,
    org_id: str,
    purge_schema: bool = False,
) -> dict[str, Any]:
    """Deactivate organization, suspend its API keys, and evict from Redis."""
    stmt = select(Organization).where(Organization.id == org_id)
    result = await db.execute(stmt)
    org = result.scalar_one_or_none()
    if org is None:
        raise NotFoundError(f"Organization '{org_id}' not found")

    org.status = "suspended"

    # Suspend linked API keys and evict from Redis
    keys_stmt = select(ApiKey).where(ApiKey.org_id == org_id)
    keys_res = await db.execute(keys_stmt)
    keys = keys_res.scalars().all()
    evicted_keys = 0
    for key in keys:
        key.status = "suspended"
        key.is_revoked = True
        await redis.delete(f"apikey:{key.key_hash}", f"api_key:{key.key_hash}")
        evicted_keys += 1

    schema_purged = False
    if purge_schema:
        try:
            await db.execute(
                text(f'DROP SCHEMA IF EXISTS "{org.schema_name}" CASCADE;')
            )
            schema_purged = True
        except Exception as e:  # noqa: BLE001
            logger.warning("Error dropping schema %s: %s", org.schema_name, e)

    await db.commit()
    return {
        "org_id": org_id,
        "status": "suspended",
        "evicted_api_keys_count": evicted_keys,
        "schema_name": org.schema_name,
        "schema_purged": schema_purged,
    }
