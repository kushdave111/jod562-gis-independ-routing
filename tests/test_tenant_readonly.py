"""Tests for read-only database role safety in tenant schema provisioning/sync."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from jod562_gis_backend.db import tenant


class _FakePgConnection:
    """Lightweight non-MagicMock connection double simulating a read-only Postgres role."""

    def __init__(
        self,
        *,
        db_create: bool,
        schema_exists: bool,
        schema_create: bool,
    ) -> None:
        self.dialect = SimpleNamespace(name="postgresql")
        self.db_create = db_create
        self.schema_exists = schema_exists
        self.schema_create = schema_create
        self.executed_sql: list[str] = []
        self.run_sync_called = False

    async def execute(self, stmt, params=None):
        sql_str = str(stmt)
        self.executed_sql.append(sql_str)
        res = MagicMock()
        if "has_database_privilege" in sql_str and "schema_exists" in sql_str:
            res.first.return_value = (self.db_create, self.schema_exists, self.schema_create)
        elif "has_database_privilege" in sql_str:
            res.scalar.return_value = self.db_create
        return res

    async def run_sync(self, fn):
        self.run_sync_called = True


@pytest.mark.asyncio
async def test_create_schema_skips_ddl_when_existing_schema_lacks_create_priv() -> None:
    conn = _FakePgConnection(db_create=False, schema_exists=True, schema_create=False)
    await tenant._create_schema_and_tables(conn, "org_dev")  # type: ignore[arg-type]
    assert not any("CREATE SCHEMA" in sql for sql in conn.executed_sql)
    assert conn.run_sync_called is False


@pytest.mark.asyncio
async def test_create_schema_warns_without_ddl_when_missing_schema_and_no_db_create() -> None:
    conn = _FakePgConnection(db_create=False, schema_exists=False, schema_create=False)
    await tenant._create_schema_and_tables(conn, "org_new")  # type: ignore[arg-type]
    assert not any("CREATE SCHEMA" in sql for sql in conn.executed_sql)
    assert conn.run_sync_called is False


@pytest.mark.asyncio
async def test_sync_all_org_schemas_skips_cleanly_for_readonly_role(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant._PROVISIONED_SCHEMAS.clear()
    monkeypatch.setattr(tenant, "list_org_schemas", AsyncMock(return_value=["org_dev", "org_7"]))

    conn = _FakePgConnection(db_create=False, schema_exists=True, schema_create=False)
    ensure_spy = AsyncMock()
    monkeypatch.setattr(tenant, "ensure_org_schema", ensure_spy)

    res = await tenant.sync_all_org_schemas(conn)  # type: ignore[arg-type]
    assert res == []
    ensure_spy.assert_not_awaited()
    assert "org_dev" in tenant._PROVISIONED_SCHEMAS
    assert "org_7" in tenant._PROVISIONED_SCHEMAS


@pytest.mark.asyncio
async def test_sync_all_org_schemas_respects_config_toggle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        tenant,
        "get_settings",
        lambda: SimpleNamespace(TENANT_SCHEMA_AUTO_SYNC=False),
    )
    conn = _FakePgConnection(db_create=True, schema_exists=True, schema_create=True)
    res = await tenant.sync_all_org_schemas(conn)  # type: ignore[arg-type]
    assert res == []
    assert conn.executed_sql == []
