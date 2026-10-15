"""Tests for the GIS data synchronization engine and safety guard."""

import pytest

from jod562_gis_backend.services.gis_sync_engine import (
    ALLOWED_GIS_ROOT_TABLES,
    GISSyncEngine,
    SafetyGuard,
    SafetyViolationError,
    SSHTunnelManager,
    TableSyncResult,
)


class TestSafetyGuard:
    """Verifies strict protection of non-GIS and client tables."""

    def test_all_19_gis_root_tables_are_allowed(self) -> None:
        """Ensure every one of the 19 GIS core tables is permitted."""
        for table in ALLOWED_GIS_ROOT_TABLES:
            assert SafetyGuard.is_allowed_table(table) is True
            SafetyGuard.assert_safe_table(table)

    def test_state_partitions_are_allowed(self) -> None:
        """Ensure state-wise partition children are permitted."""
        valid_partitions = [
            "road_networks_gj",
            "road_networks_dl",
            "road_networks_mh",
            "road_networks_default",
            "building_footprints_gj",
            "building_footprints_dl",
            "places_name_gj",
            "places_name_up",
        ]
        for part in valid_partitions:
            assert SafetyGuard.is_allowed_table(part) is True
            SafetyGuard.assert_safe_table(part)

    def test_client_and_tenant_tables_are_strictly_blocked(self) -> None:
        """Ensure client, auth, and application tables trigger SafetyViolationError."""
        forbidden_tables = [
            "api_keys",
            "drivers",
            "vehicles",
            "trips",
            "trip_breadcrumbs",
            "trip_waypoints",
            "tasks",
            "geofences",
            "webhook_subscriptions",
            "audit_logs",
            "usage_reconciliation_logs",
            "alembic_version",
            "users",
            "accounts",
        ]
        for table in forbidden_tables:
            assert SafetyGuard.is_allowed_table(table) is False
            with pytest.raises(SafetyViolationError) as exc_info:
                SafetyGuard.assert_safe_table(table)
            assert "SECURITY VIOLATION" in str(exc_info.value)

    def test_case_insensitivity_and_whitespace(self) -> None:
        """Ensure table safety checks are normalized."""
        assert SafetyGuard.is_allowed_table("  ROAD_NETWORKS_GJ  ") is True
        assert SafetyGuard.is_allowed_table("API_KEYS ") is False


class TestSSHTunnelManager:
    """Verifies SSH tunnel manager utility methods."""

    def test_is_port_listening_false_on_unused_port(self) -> None:
        """Ensure port listener returns False on an unused local port."""
        # Port 59999 should not be in use
        assert (
            SSHTunnelManager.is_port_listening("127.0.0.1", 59999, timeout=0.1) is False
        )


class TestTableSyncResult:
    """Verifies metrics and throughput calculations."""

    def test_throughput_calculation(self) -> None:
        """Ensure records per second throughput is calculated accurately."""
        res = TableSyncResult(
            table_name="road_networks_gj",
            source_count=100000,
            elapsed_seconds=2.0,
        )
        assert res.throughput_rps == 50000.0

    def test_zero_duration_throughput(self) -> None:
        """Ensure zero division is safely handled."""
        res = TableSyncResult(
            table_name="empty_table", source_count=0, elapsed_seconds=0.0
        )
        assert res.throughput_rps == 0.0


class TestGISSyncEngineUnit:
    """Verifies unit configuration of the engine."""

    def test_worker_clamping(self) -> None:
        """Ensure concurrency workers are clamped between 1 and 8."""
        engine_low = GISSyncEngine(
            "postgresql://a:b@h:1/d", "postgresql://a:b@h:2/d", max_workers=0
        )
        assert engine_low.max_workers == 1

        engine_high = GISSyncEngine(
            "postgresql://a:b@h:1/d", "postgresql://a:b@h:2/d", max_workers=20
        )
        assert engine_high.max_workers == 8

    def test_write_sync_audit_log(self, tmp_path) -> None:
        """Ensure structured JSON audit log records are written accurately."""
        import json

        from jod562_gis_backend.services.gis_sync_engine import write_sync_audit_log

        results = [
            TableSyncResult(
                table_name="state_boundary",
                source_count=36,
                target_count_after=36,
                status="SYNCED",
                elapsed_seconds=0.5,
            )
        ]
        log_file = write_sync_audit_log(
            results=results,
            target_env="stg",
            source_host="192.168.0.127",
            target_host="127.0.0.1:15432",
            target_db="jod562_stg",
            dry_run=False,
            log_dir=tmp_path,
        )
        assert log_file.exists()
        lines = log_file.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1
        data = json.loads(lines[0])
        assert data["environment"] == "stg"
        assert data["status"] == "SUCCESS"
        assert data["total_source_rows"] == 36
        assert data["total_target_rows"] == 36

    def test_incremental_delta_result_metrics(self) -> None:
        """Ensure delta upsert tracking (+inserted, ~updated, -skipped) calculates properly."""
        res = TableSyncResult(
            table_name="road_networks_gj",
            source_count=1000,
            target_count_before=800,
            target_count_after=1000,
            rows_inserted=200,
            rows_updated=50,
            rows_skipped=750,
            status="SYNCED",
            elapsed_seconds=1.5,
        )
        assert res.rows_inserted == 200
        assert res.rows_updated == 50
        assert res.rows_skipped == 750
        assert res.target_count_after == 1000
        assert res.throughput_rps == pytest.approx(666.67, rel=1e-2)

    def test_up_to_date_status_metric(self) -> None:
        """Ensure UP-TO-DATE tables correctly retain before/after count and full skip count."""
        res = TableSyncResult(
            table_name="state_boundary",
            source_count=40,
            target_count_before=40,
            target_count_after=40,
            rows_inserted=0,
            rows_updated=0,
            rows_skipped=40,
            status="UP-TO-DATE",
            elapsed_seconds=0.05,
        )
        assert res.status == "UP-TO-DATE"
        assert res.rows_skipped == 40
        assert res.rows_inserted == 0
        assert res.rows_updated == 0
