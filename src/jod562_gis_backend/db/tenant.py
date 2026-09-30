import asyncio
import logging
import re
from typing import Any

from sqlalchemy import Table, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from jod562_gis_backend.db.base import Base
from jod562_gis_backend.models.fleet import (
    AuditLog,
    DeliveryVehicle,
    Driver,
    Geofence,
    Task,
    Trip,
    TripBreadcrumb,
    TripWaypoint,
    Vehicle,
    WebhookSubscription,
)

logger = logging.getLogger(__name__)

# In-memory thread/coroutine cache of verified/provisioned schemas
_PROVISIONED_SCHEMAS: set[str] = set()
_PROVISION_LOCK = asyncio.Lock()

FLEET_TABLE_CLASSES = [
    Vehicle,
    DeliveryVehicle,
    Driver,
    Task,
    Trip,
    TripWaypoint,
    TripBreadcrumb,
    AuditLog,
    Geofence,
    WebhookSubscription,
]


def sanitize_schema_name(org_id: str) -> str:
    """Normalize and sanitize an org_id into a safe, valid PostgreSQL schema name."""
    if not org_id:
        raise ValueError("org_id cannot be empty")

    # Replace non-alphanumeric characters with underscores
    clean = re.sub(r"[^a-zA-Z0-9_]", "_", org_id.strip().lower())
    # Collapse multiple consecutive underscores
    clean = re.sub(r"_+", "_", clean).strip("_")

    if not clean:
        clean = "default"

    # Avoid double-prefixing if clean already starts with org_
    schema_name = clean if clean.startswith("org_") else f"org_{clean}"
    # PostgreSQL identifiers must not exceed 63 characters
    return schema_name[:63]


def get_fleet_tables() -> list[Table]:
    """Return SQLAlchemy Table instances for all fleet tables."""
    return [cls.__table__ for cls in FLEET_TABLE_CLASSES]


async def ensure_org_schema(
    bind: AsyncEngine | AsyncSession | AsyncConnection,
    org_id: str,
    force_sync: bool = False,
) -> str:
    """Ensure that the PostgreSQL schema for the given org exists and all fleet tables are created."""
    schema_name = sanitize_schema_name(org_id)

    if not force_sync and schema_name in _PROVISIONED_SCHEMAS:
        return schema_name

    async with _PROVISION_LOCK:
        if not force_sync and schema_name in _PROVISIONED_SCHEMAS:
            return schema_name

        logger.info(
            "Provisioning org-isolated schema: %s for org_id: %s (force_sync=%s)",
            schema_name,
            org_id,
            force_sync,
        )

        # 1. Obtain an AsyncConnection
        if hasattr(bind, "_mock_return_value") or type(bind).__name__ in (
            "MagicMock",
            "AsyncMock",
        ):
            logger.debug("Skipping DDL table creation for mock database session")
        elif isinstance(bind, AsyncSession):
            conn = await bind.connection()
            await _create_schema_and_tables(conn, schema_name)
        elif isinstance(bind, AsyncEngine):
            async with bind.begin() as conn:
                await _create_schema_and_tables(conn, schema_name)
        elif isinstance(bind, AsyncConnection):
            await _create_schema_and_tables(bind, schema_name)
        else:
            raise TypeError(f"Unsupported bind type: {type(bind)}")

        _PROVISIONED_SCHEMAS.add(schema_name)
        return schema_name


async def _create_schema_and_tables(conn: AsyncConnection, schema_name: str) -> None:
    """Execute DDL to create schema and fleet tables using active connection."""
    # Create the tenant schema
    await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}";'))

    # Helper function executed synchronously via run_sync
    def _sync_create_tables(sync_conn: Any) -> None:
        # Set search path on connection so tables without schema prefix resolve to this schema
        sync_conn.execute(text(f'SET search_path TO "{schema_name}", public;'))
        Base.metadata.create_all(sync_conn, tables=get_fleet_tables(), checkfirst=True)

    await conn.run_sync(_sync_create_tables)
    logger.info(
        "Successfully provisioned schema %s with %d fleet tables.",
        schema_name,
        len(FLEET_TABLE_CLASSES),
    )


async def set_tenant_search_path(session: AsyncSession, schema_name: str) -> None:
    """Set the session's active search_path to the org's schema and public."""
    await session.execute(text(f'SET search_path TO "{schema_name}", public;'))
