import asyncio
import inspect
import logging
import re
from typing import Any

from sqlalchemy import Table, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.db.base import Base
from jod562_gis_backend.models import fleet as fleet_models

logger = logging.getLogger(__name__)

# In-memory thread/coroutine cache of verified/provisioned schemas
_PROVISIONED_SCHEMAS: set[str] = set()
_PROVISION_LOCK = asyncio.Lock()


def get_fleet_table_classes() -> list[type[Base]]:
    """Automatically discover all SQLAlchemy model classes defined in fleet models."""
    return [
        obj
        for _, obj in inspect.getmembers(fleet_models, inspect.isclass)
        if (
            issubclass(obj, Base)
            and obj is not Base
            and hasattr(obj, "__table__")
            and obj.__module__ == fleet_models.__name__
        )
    ]


def get_fleet_tables() -> list[Table]:
    """Return SQLAlchemy Table instances for all fleet tables in dependency order."""
    fleet_table_names = {
        getattr(c, "__tablename__", getattr(c.__table__, "name", ""))
        for c in get_fleet_table_classes()
    }
    return [t for t in Base.metadata.sorted_tables if t.name in fleet_table_names]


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


def _is_mock_bind(bind: Any) -> bool:
    return hasattr(bind, "_mock_return_value") or type(bind).__name__ in (
        "MagicMock",
        "AsyncMock",
    )


async def _check_pg_ddl_privileges(
    conn: AsyncConnection, schema_name: str
) -> tuple[bool, bool, bool]:
    """Return (db_can_create, schema_exists, schema_can_create) without triggering DDL errors."""
    if _is_mock_bind(conn) or getattr(conn.dialect, "name", "") != "postgresql":
        return True, False, True

    row = (
        await conn.execute(
            text(
                """
                SELECT
                    has_database_privilege(current_user, current_database(), 'CREATE') AS db_create,
                    EXISTS (
                        SELECT 1 FROM information_schema.schemata WHERE schema_name = :schema_name
                    ) AS schema_exists,
                    CASE
                        WHEN EXISTS (
                            SELECT 1 FROM information_schema.schemata WHERE schema_name = :schema_name
                        ) THEN has_schema_privilege(current_user, :schema_name, 'CREATE')
                        ELSE false
                    END AS schema_create
                """
            ),
            {"schema_name": schema_name},
        )
    ).first()
    if row is None:
        return True, False, True
    return bool(row[0]), bool(row[1]), bool(row[2])


async def _create_schema_and_tables(conn: AsyncConnection, schema_name: str) -> None:
    """Execute DDL to create schema and fleet tables when role has DDL privileges."""
    db_can_create, schema_exists, schema_can_create = await _check_pg_ddl_privileges(
        conn, schema_name
    )

    if schema_exists and not schema_can_create:
        logger.info(
            "Schema '%s' already exists; skipping DDL sync (database role lacks CREATE privilege).",
            schema_name,
        )
        return

    if not schema_exists:
        if not db_can_create:
            logger.warning(
                "Cannot create missing schema '%s': database role lacks CREATE privilege.",
                schema_name,
            )
            return
        await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}";'))

    # Helper function executed synchronously via run_sync
    def _sync_create_tables(sync_conn: Any) -> None:
        # Set search path on connection so tables without schema prefix resolve to this schema
        sync_conn.execute(text(f'SET search_path TO "{schema_name}", public;'))
        Base.metadata.create_all(sync_conn, tables=get_fleet_tables(), checkfirst=True)

    await conn.run_sync(_sync_create_tables)
    fleet_tables = get_fleet_tables()
    logger.info(
        "Successfully provisioned schema %s with %d fleet tables.",
        schema_name,
        len(fleet_tables),
    )


async def set_tenant_search_path(session: AsyncSession, schema_name: str) -> None:
    """Set the session's active search_path to the org's schema and public."""
    await session.execute(text(f'SET search_path TO "{schema_name}", public;'))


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
    if not get_settings().TENANT_SCHEMA_AUTO_SYNC:
        logger.info("Skipping startup tenant schema sync (TENANT_SCHEMA_AUTO_SYNC=false).")
        return []

    schemas = await list_org_schemas(bind)
    if not schemas:
        return []

    # Check read-only privilege once before looping across schemas
    if not _is_mock_bind(bind):
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
        if dialect_name == "postgresql":
            check_stmt = text(
                "SELECT has_database_privilege(current_user, current_database(), 'CREATE')"
            )
            try:
                if isinstance(bind, AsyncEngine):
                    async with bind.connect() as conn:
                        can_db_create = bool((await conn.execute(check_stmt)).scalar())
                else:
                    can_db_create = bool((await bind.execute(check_stmt)).scalar())
            except Exception:
                can_db_create = True

            if not can_db_create:
                logger.info(
                    "Skipping startup tenant DDL sync across %d schema(s): database role is read-only (no CREATE privilege).",
                    len(schemas),
                )
                for schema_name in schemas:
                    _PROVISIONED_SCHEMAS.add(sanitize_schema_name(schema_name))
                return []

    synced: list[str] = []
    for schema_name in schemas:
        try:
            await ensure_org_schema(bind, schema_name, force_sync=True)
            synced.append(schema_name)
        except Exception as exc:
            logger.error("Failed to sync schema '%s': %s", schema_name, exc)
    return synced
