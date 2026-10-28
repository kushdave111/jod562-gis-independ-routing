import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.core.logging import (
    DateFolderLogHandler,
    LoggingManager,
    cleanup_old_logs,
    org_id_ctx,
)
from jod562_gis_backend.main import create_app
from scripts.migrate_log_structure import migrate_logs


def test_date_folder_log_handler_creates_categorized_and_org_logs(tmp_path: Path):
    log_dir = tmp_path / "test_logs"
    handler = DateFolderLogHandler(base_dir=log_dir, max_bytes=1024 * 1024)

    date_str = datetime.now(UTC).strftime("%Y-%m-%d")

    # 1. General application info log
    r1 = logging.LogRecord(
        name="test_system_logger",
        level=logging.INFO,
        pathname="main.py",
        lineno=10,
        msg="Application initialized successfully",
        args=(),
        exc_info=None,
    )
    handler.emit(r1)

    # 2. Warning / Error log
    r2 = logging.LogRecord(
        name="test_system_logger",
        level=logging.WARNING,
        pathname="db.py",
        lineno=20,
        msg="Database connection latency elevated",
        args=(),
        exc_info=None,
    )
    r3 = logging.LogRecord(
        name="test_system_logger",
        level=logging.ERROR,
        pathname="routing.py",
        lineno=30,
        msg="Failed to reach routing service",
        args=(),
        exc_info=None,
    )
    handler.emit(r2)
    handler.emit(r3)

    # 3. Scheduler log
    r_sched = logging.LogRecord(
        name="jod562_gis_backend.core.scheduler",
        level=logging.INFO,
        pathname="scheduler.py",
        lineno=40,
        msg="Executing usage batch flush job",
        args=(),
        exc_info=None,
    )
    handler.emit(r_sched)

    # 4. Webhook log
    r_webhook = logging.LogRecord(
        name="jod562_gis_backend.services.fleet.webhooks",
        level=logging.INFO,
        pathname="webhooks.py",
        lineno=50,
        msg="Dispatched driver arrival webhook",
        args=(),
        exc_info=None,
    )
    handler.emit(r_webhook)

    # 5. Access log
    r_access = logging.LogRecord(
        name="jod562_gis_backend.access",
        level=logging.INFO,
        pathname="request_context.py",
        lineno=60,
        msg="GET /v1/fleet/tasks 200 - 12.5ms",
        args=(),
        exc_info=None,
    )
    handler.emit(r_access)

    # 6. Tenant-specific log via org_id_ctx
    org_token = org_id_ctx.set("org_alpha_logistics")
    try:
        r_org = logging.LogRecord(
            name="jod562_gis_backend.services.fleet.tasks",
            level=logging.INFO,
            pathname="tasks.py",
            lineno=70,
            msg="Tenant-specific task assigned",
            args=(),
            exc_info=None,
        )
        handler.emit(r_org)
    finally:
        org_id_ctx.reset(org_token)

    handler.close()

    # Assertions for date-first layout: logs/YYYY-MM-DD/{system, orgs}
    date_dir = log_dir / date_str
    assert date_dir.is_dir()

    system_dir = date_dir / "system"
    assert system_dir.is_dir()

    app_log = system_dir / "app.log"
    assert app_log.is_file()
    app_text = app_log.read_text(encoding="utf-8")
    assert "Application initialized successfully" in app_text
    assert "[INFO ]" in app_text or "INFO" in app_text

    # error.log is structured JSON (hybrid mode)
    error_log = system_dir / "error.log"
    assert error_log.is_file()
    error_lines = [
        json.loads(line)
        for line in error_log.read_text(encoding="utf-8").strip().splitlines()
    ]
    assert len(error_lines) == 2
    assert any("latency elevated" in entry["message"] for entry in error_lines)
    assert any("Failed to reach routing" in entry["message"] for entry in error_lines)

    sched_log = system_dir / "scheduler.log"
    assert sched_log.is_file()
    sched_text = sched_log.read_text(encoding="utf-8")
    assert "Executing usage batch flush job" in sched_text

    webhook_log = system_dir / "webhook.log"
    assert webhook_log.is_file()
    webhook_text = webhook_log.read_text(encoding="utf-8")
    assert "Dispatched driver arrival webhook" in webhook_text

    access_log = system_dir / "access.log"
    assert access_log.is_file()
    access_text = access_log.read_text(encoding="utf-8")
    assert "GET /v1/fleet/tasks 200" in access_text

    # Org-specific log: logs/YYYY-MM-DD/orgs/org_alpha_logistics.log
    org_file = date_dir / "orgs" / "org_alpha_logistics.log"
    assert org_file.is_file()
    org_text = org_file.read_text(encoding="utf-8")
    assert "Tenant-specific task assigned" in org_text
    assert "[org:org_alpha_logistics]" in org_text


def test_date_folder_log_handler_json_mode(tmp_path: Path):
    """Ensure file_format='json' forces pure JSON across all log files."""
    log_dir = tmp_path / "test_json_logs"
    handler = DateFolderLogHandler(
        base_dir=log_dir, max_bytes=1024 * 1024, file_format="json"
    )

    date_str = datetime.now(UTC).strftime("%Y-%m-%d")
    record = logging.LogRecord(
        name="test_json_logger",
        level=logging.INFO,
        pathname="test.py",
        lineno=1,
        msg="Pure JSON entry",
        args=(),
        exc_info=None,
    )
    handler.emit(record)
    handler.close()

    app_log = log_dir / date_str / "system" / "app.log"
    assert app_log.is_file()
    data = json.loads(app_log.read_text(encoding="utf-8").strip())
    assert data["message"] == "Pure JSON entry"


def test_cleanup_old_logs(tmp_path: Path):
    log_dir = tmp_path / "retention_logs"

    now = datetime.now(UTC)
    old_date = (now - timedelta(days=45)).strftime("%Y-%m-%d")
    recent_date = (now - timedelta(days=5)).strftime("%Y-%m-%d")

    # 1. Date-first folders: logs/YYYY-MM-DD/
    old_date_dir = log_dir / old_date / "system"
    old_date_dir.mkdir(parents=True)
    (old_date_dir / "app.log").write_text(
        "old date-first system data", encoding="utf-8"
    )

    recent_date_dir = log_dir / recent_date / "system"
    recent_date_dir.mkdir(parents=True)
    (recent_date_dir / "app.log").write_text("recent date-first data", encoding="utf-8")

    # 2. Legacy system dirs: logs/system/YYYY-MM-DD
    old_legacy_system = log_dir / "system" / old_date
    old_legacy_system.mkdir(parents=True)
    (old_legacy_system / "app.log").write_text("old legacy system", encoding="utf-8")

    # 3. Legacy org dirs: logs/orgs/{org_id}/YYYY-MM-DD.log
    org_dir = log_dir / "orgs" / "org_express"
    org_dir.mkdir(parents=True)
    (org_dir / f"{old_date}.log").write_text("old org log", encoding="utf-8")
    (org_dir / f"{recent_date}.log").write_text("recent org log", encoding="utf-8")

    # Run cleanup with 30-day retention
    purged = cleanup_old_logs(log_dir, retention_days=30)
    assert purged >= 3

    # Old date-first dir deleted, recent preserved
    assert not (log_dir / old_date).exists()
    assert (log_dir / recent_date).exists()
    assert (recent_date_dir / "app.log").is_file()

    # Legacy old system dir deleted
    assert not old_legacy_system.exists()

    # Legacy old org file deleted, recent preserved
    assert not (org_dir / f"{old_date}.log").exists()
    assert (org_dir / f"{recent_date}.log").is_file()


@pytest.mark.asyncio
async def test_request_context_middleware_emits_access_log(tmp_path: Path):
    log_dir = tmp_path / "middleware_logs"

    # Configure LoggingManager to use this directory
    LoggingManager.configure(
        level=logging.INFO,
        log_format="text",
        file_logging_enabled=True,
        log_dir=log_dir,
    )

    try:
        app = create_app()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/health", headers={"X-Org-ID": "org_health_check"})
            assert resp.status_code == 200

        date_str = datetime.now(UTC).strftime("%Y-%m-%d")
        access_file = log_dir / date_str / "system" / "access.log"
        assert access_file.is_file()

        access_text = access_file.read_text(encoding="utf-8")
        assert "/health" in access_text
        assert "200" in access_text
        assert "[org:org_health_check]" in access_text

        # Also check org-wise log for org_health_check: logs/YYYY-MM-DD/orgs/org_health_check.log
        org_file = log_dir / date_str / "orgs" / "org_health_check.log"
        assert org_file.is_file()
        org_text = org_file.read_text(encoding="utf-8")
        assert "/health" in org_text
    finally:
        LoggingManager.configure(level=logging.INFO, log_format="text")


def test_migrate_logs_script(tmp_path: Path):
    """Test full migration from legacy layout to date-first layout."""
    test_logs = tmp_path / "legacy_logs"
    test_logs.mkdir()

    # 1. Legacy system log
    leg_sys = test_logs / "system" / "2026-10-15"
    leg_sys.mkdir(parents=True)
    (leg_sys / "app.log").write_text("system log content", encoding="utf-8")

    # 2. Legacy org log
    leg_org = test_logs / "orgs" / "org_delta"
    leg_org.mkdir(parents=True)
    (leg_org / "2026-10-15.log").write_text("org delta log content", encoding="utf-8")

    # 3. Legacy root audit file
    audit_file = test_logs / "spatial_sync_audit.jsonl"
    audit_record = json.dumps(
        {"timestamp": "2026-10-15T12:00:00Z", "status": "SUCCESS"}
    )
    audit_file.write_text(audit_record + "\n", encoding="utf-8")

    # Run migration
    summary = migrate_logs(log_dir_path=test_logs, dry_run=False, backup=False)
    assert summary["system"] == 1
    assert summary["orgs"] == 1
    assert summary["audit"] == 1

    # Verify target structure
    assert (test_logs / "2026-10-15" / "system" / "app.log").is_file()
    assert (test_logs / "2026-10-15" / "orgs" / "org_delta.log").is_file()
    assert (test_logs / "2026-10-15" / "audit" / "spatial_sync.jsonl").is_file()

    # Verify legacy root and folders are cleaned up
    assert not audit_file.exists()
    assert not (test_logs / "system").exists()
    assert not (test_logs / "orgs").exists()
