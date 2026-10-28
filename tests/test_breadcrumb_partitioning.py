from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from jod562_gis_backend.db.tenant import (
    ensure_breadcrumb_partitions,
    get_monthly_partition_specs,
)
from jod562_gis_backend.models.fleet import TripBreadcrumb


def test_trip_breadcrumb_partition_table_args():
    """Verify TripBreadcrumb model defines PostgreSQL range partitioning and composite primary key."""
    # Check table args
    table_args = TripBreadcrumb.__table_args__
    assert any(
        isinstance(arg, dict)
        and arg.get("postgresql_partition_by") == "RANGE (recorded_at)"
        for arg in table_args
    ), "TripBreadcrumb missing postgresql_partition_by RANGE (recorded_at)"

    # Verify primary keys on table
    table = TripBreadcrumb.__table__
    pk_cols = [c.name for c in table.primary_key.columns]
    assert "id" in pk_cols
    assert "recorded_at" in pk_cols


def test_get_monthly_partition_specs_rollover():
    """Verify monthly partition specs handle year rollovers properly."""
    # Reference in December 2026: 1 behind (Nov 2026), current (Dec 2026), 2 ahead (Jan 2027, Feb 2027)
    dec_2026 = datetime(2026, 12, 15, 10, 0, 0, tzinfo=UTC)
    specs = get_monthly_partition_specs(
        reference_date=dec_2026,
        months_behind=1,
        months_ahead=2,
    )
    assert len(specs) == 4

    suffixes = [s[0] for s in specs]
    assert suffixes == ["2026_11", "2026_12", "2027_01", "2027_02"]

    # Check boundaries for 2027_01
    s_jan = specs[2]
    assert s_jan[1] == datetime(2027, 1, 1, 0, 0, 0, tzinfo=UTC)
    assert s_jan[2] == datetime(2027, 2, 1, 0, 0, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_ensure_breadcrumb_partitions_postgresql_ddl():
    """Verify ensure_breadcrumb_partitions constructs default and monthly partition DDLs on PostgreSQL dialect."""
    mock_conn = AsyncMock()
    mock_conn.dialect = MagicMock()
    mock_conn.dialect.name = "postgresql"

    ref_date = datetime(2026, 10, 15, 0, 0, 0, tzinfo=UTC)
    created = await ensure_breadcrumb_partitions(
        conn=mock_conn,
        schema_name="org_enterprise_1",
        reference_date=ref_date,
        months_behind=1,
        months_ahead=2,
    )

    assert "trip_breadcrumbs_default" in created
    assert "trip_breadcrumbs_2026_09" in created
    assert "trip_breadcrumbs_2026_10" in created
    assert "trip_breadcrumbs_2026_11" in created
    assert "trip_breadcrumbs_2026_12" in created

    # Check that DDL execution calls occurred
    executed_statements = [
        str(call.args[0]) for call in mock_conn.execute.call_args_list
    ]
    assert any("trip_breadcrumbs_default" in s for s in executed_statements)
    assert any("trip_breadcrumbs_2026_10" in s for s in executed_statements)


@pytest.mark.asyncio
async def test_ensure_breadcrumb_partitions_skips_non_postgres():
    """Verify ensure_breadcrumb_partitions cleanly returns empty list for non-PostgreSQL dialects (e.g. SQLite)."""
    mock_conn = AsyncMock()
    mock_conn.dialect = MagicMock()
    mock_conn.dialect.name = "sqlite"

    created = await ensure_breadcrumb_partitions(
        conn=mock_conn,
        schema_name="org_test",
    )
    assert created == []
    mock_conn.execute.assert_not_called()
