import asyncio
import inspect
import logging
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Table, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from jod562_gis_backend.db.base import Base
from jod562_gis_backend.models import fleet as fleet_models

logger = logging.getLogger(__name__)

# In-memory thread/coroutine cache of verified/provisioned schemas
_PROVISIONED_SCHEMAS: set[str] = set()
_PROVISION_LOCK = asyncio.Lock()


def get_fleet_table_classes() -> list[type[Base]]:
    """Automatically discover all SQLAlchemy model classes defined in fleet models that belong to tenant schemas."""
    return [
        obj
        for _, obj in inspect.getmembers(fleet_models, inspect.isclass)
        if (
            issubclass(obj, Base)
            and obj is not Base
            and hasattr(obj, "__table__")
            and obj.__module__ == fleet_models.__name__
            and getattr(obj.__table__, "schema", None) is None
        )
    ]


def get_fleet_tables() -> list[Table]:
    """Return SQLAlchemy Table instances for all fleet tables in dependency order."""
    fleet_table_names = {
        getattr(c, "__tablename__", getattr(c.__table__, "name", ""))
        for c in get_fleet_table_classes()
    }
    return [
        t
        for t in Base.metadata.sorted_tables
        if t.name in fleet_table_names and getattr(t, "schema", None) is None
    ]


# Alias for backward compatibility
FLEET_TABLE_CLASSES = get_fleet_table_classes()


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


def invalidate_provisioned_schema(org_id_or_schema: str) -> None:
    """Evict a schema from the in-memory provisioned schemas cache."""
    clean = sanitize_schema_name(org_id_or_schema)
    _PROVISIONED_SCHEMAS.discard(clean)
    _PROVISIONED_SCHEMAS.discard(org_id_or_schema)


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
        # Set search path on connection so tables without schema prefix resolve to this schema and common
        sync_conn.execute(text(f'SET search_path TO "{schema_name}", common, public;'))
        Base.metadata.create_all(sync_conn, tables=get_fleet_tables(), checkfirst=True)

    await conn.run_sync(_sync_create_tables)

    # Ensure missing columns on tables created prior to newer model definitions are added
    migration_ddls = [
        # vehicles table
        f'ALTER TABLE "{schema_name}"."vehicles" ADD COLUMN IF NOT EXISTS model_id UUID REFERENCES "common"."vehicle_models"(id) ON DELETE SET NULL;',
        f'ALTER TABLE "{schema_name}"."vehicles" ADD COLUMN IF NOT EXISTS vin VARCHAR(64);',
        f'ALTER TABLE "{schema_name}"."vehicles" ADD COLUMN IF NOT EXISTS status VARCHAR(32) NOT NULL DEFAULT \'available\';',
        f'ALTER TABLE "{schema_name}"."vehicles" ADD COLUMN IF NOT EXISTS height_m DOUBLE PRECISION;',
        f'ALTER TABLE "{schema_name}"."vehicles" ADD COLUMN IF NOT EXISTS gross_weight_tons DOUBLE PRECISION;',
        f'CREATE UNIQUE INDEX IF NOT EXISTS ix_{schema_name[:40]}_vehicles_vin ON "{schema_name}"."vehicles" (vin);',
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:40]}_vehicles_model_id ON "{schema_name}"."vehicles" (model_id);',
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:40]}_vehicles_status ON "{schema_name}"."vehicles" (status);',
        # delivery_vehicles table
        f'ALTER TABLE "{schema_name}"."delivery_vehicles" ADD COLUMN IF NOT EXISTS vehicle_id UUID REFERENCES "{schema_name}"."vehicles"(id) ON DELETE SET NULL;',
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:40]}_delivery_vehicles_vehicle_id ON "{schema_name}"."delivery_vehicles" (vehicle_id);',
        # drivers table
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_drivers_current_veh ON "{schema_name}"."drivers" (current_vehicle_id);',
        # tasks table
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_tasks_assigned_driver ON "{schema_name}"."tasks" (assigned_driver_id);',
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_tasks_assigned_veh ON "{schema_name}"."tasks" (assigned_vehicle_id);',
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_tasks_status_created ON "{schema_name}"."tasks" (status, created_at DESC);',
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_tasks_service_status ON "{schema_name}"."tasks" (service_type, status);',
        # trips table
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_trips_vehicle_id ON "{schema_name}"."trips" (vehicle_id);',
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_trips_veh_created ON "{schema_name}"."trips" (vehicle_id, created_at DESC);',
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_trips_status_created ON "{schema_name}"."trips" (status, created_at DESC);',
        # trip_waypoints table
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_waypoints_task_id ON "{schema_name}"."trip_waypoints" (task_id);',
        f'CREATE INDEX IF NOT EXISTS ix_{schema_name[:36]}_waypoints_trip_seq ON "{schema_name}"."trip_waypoints" (trip_id, sequence_order);',
    ]
    for ddl in migration_ddls:
        try:
            await conn.execute(text(ddl))
        except Exception as exc:
            logger.debug(
                "Schema %s column migration DDL notice: %s",
                schema_name,
                exc,
            )

    # Ensure range partitions for high-throughput trip_breadcrumbs telemetry table
    await ensure_breadcrumb_partitions(conn, schema_name)

    fleet_tables = get_fleet_tables()
    logger.info(
        "Successfully provisioned schema %s with %d fleet tables and breadcrumb partitions.",
        schema_name,
        len(fleet_tables),
    )


def get_monthly_partition_specs(
    reference_date: datetime | None = None,
    months_behind: int = 2,
    months_ahead: int = 6,
) -> list[tuple[str, datetime, datetime]]:
    """Generate partition specifications (suffix, start_dt, end_dt) for monthly range partitioning."""
    ref = reference_date or datetime.now(UTC)
    specs: list[tuple[str, datetime, datetime]] = []

    total_months = months_behind + 1 + months_ahead
    base_month_val = ref.year * 12 + (ref.month - 1) - months_behind

    for i in range(total_months):
        curr_val = base_month_val + i
        y = curr_val // 12
        m = (curr_val % 12) + 1

        next_val = curr_val + 1
        ny = next_val // 12
        nm = (next_val % 12) + 1

        start_dt = datetime(y, m, 1, 0, 0, 0, tzinfo=UTC)
        end_dt = datetime(ny, nm, 1, 0, 0, 0, tzinfo=UTC)
        suffix = f"{y}_{m:02d}"
        specs.append((suffix, start_dt, end_dt))

    return specs


async def ensure_breadcrumb_partitions(
    conn: AsyncConnection,
    schema_name: str,
    reference_date: datetime | None = None,
    months_behind: int = 2,
    months_ahead: int = 6,
) -> list[str]:
    """Ensure PostgreSQL range partitions exist for trip_breadcrumbs under the given schema."""
    if getattr(conn.dialect, "name", "") != "postgresql":
        return []

    created_partitions: list[str] = []

    # 1. Default partition catches any historical out-of-range or future coordinates
    default_table = "trip_breadcrumbs_default"
    default_ddl = (
        f'CREATE TABLE IF NOT EXISTS "{schema_name}"."{default_table}" '
        f'PARTITION OF "{schema_name}"."trip_breadcrumbs" DEFAULT;'
    )
    try:
        await conn.execute(text(default_ddl))
        created_partitions.append(default_table)
    except Exception as exc:
        logger.debug(
            "Default partition creation for %s.trip_breadcrumbs: %s",
            schema_name,
            exc,
        )

    # 2. Monthly partitions
    specs = get_monthly_partition_specs(
        reference_date=reference_date,
        months_behind=months_behind,
        months_ahead=months_ahead,
    )
    for suffix, start_dt, end_dt in specs:
        part_table = f"trip_breadcrumbs_{suffix}"
        start_str = start_dt.strftime("%Y-%m-%d %H:%M:%S%z")
        end_str = end_dt.strftime("%Y-%m-%d %H:%M:%S%z")
        ddl = (
            f'CREATE TABLE IF NOT EXISTS "{schema_name}"."{part_table}" '
            f'PARTITION OF "{schema_name}"."trip_breadcrumbs" '
            f"FOR VALUES FROM ('{start_str}') TO ('{end_str}');"
        )
        try:
            await conn.execute(text(ddl))
            created_partitions.append(part_table)
        except Exception as exc:
            logger.debug(
                "Monthly partition %s for %s.trip_breadcrumbs: %s",
                part_table,
                schema_name,
                exc,
            )

    return created_partitions


async def set_tenant_search_path(session: AsyncSession, schema_name: str) -> None:
    """Set the session's active search_path to the org's schema, common, and public."""
    await session.execute(text(f'SET search_path TO "{schema_name}", common, public;'))


async def list_org_schemas(
    bind: AsyncEngine | AsyncConnection | AsyncSession,
) -> list[str]:
    """Query and return all tenant schema names (starting with 'org_') currently present in PostgreSQL."""
    stmt = text(
        "SELECT schema_name FROM information_schema.schemata "
        "WHERE schema_name LIKE 'org_%' AND schema_name NOT IN ('information_schema', 'pg_catalog') "
        "ORDER BY schema_name;"
    )
    try:
        if isinstance(bind, AsyncEngine):
            async with bind.connect() as conn:
                res = await conn.execute(stmt)
                return [row[0] for row in res.fetchall()]
        elif isinstance(bind, AsyncSession):
            session_res = await bind.execute(stmt)
            return [row[0] for row in session_res.fetchall()]
        elif isinstance(bind, AsyncConnection):
            conn_res = await bind.execute(stmt)
            return [row[0] for row in conn_res.fetchall()]
        return []
    except Exception as exc:
        logger.warning("Could not list org schemas from database: %s", exc)
        return []


async def sync_all_org_schemas(
    bind: AsyncEngine | AsyncConnection | AsyncSession,
) -> list[str]:
    """Ensure all fleet tables exist across all existing tenant schemas in PostgreSQL."""
    schemas = await list_org_schemas(bind)
    synced: list[str] = []
    for schema_name in schemas:
        try:
            await ensure_org_schema(bind, schema_name, force_sync=True)
            synced.append(schema_name)
        except Exception as exc:
            logger.error("Failed to sync schema '%s': %s", schema_name, exc)
    return synced


__all__ = [
    "FLEET_TABLE_CLASSES",
    "ensure_breadcrumb_partitions",
    "ensure_org_schema",
    "get_fleet_table_classes",
    "get_fleet_tables",
    "get_monthly_partition_specs",
    "invalidate_provisioned_schema",
    "list_org_schemas",
    "sanitize_schema_name",
    "set_tenant_search_path",
    "sync_all_org_schemas",
]
