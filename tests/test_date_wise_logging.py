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

    # Assertions
    system_dir = log_dir / "system" / date_str
    assert system_dir.is_dir()

    app_log = system_dir / "app.log"
    assert app_log.is_file()
    app_lines = [
        json.loads(line)
        for line in app_log.read_text(encoding="utf-8").strip().splitlines()
    ]
    assert len(app_lines) >= 6
    assert any("Application initialized" in entry["message"] for entry in app_lines)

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
    sched_lines = [
        json.loads(line)
        for line in sched_log.read_text(encoding="utf-8").strip().splitlines()
    ]
    assert any("Executing usage batch" in entry["message"] for entry in sched_lines)

    webhook_log = system_dir / "webhook.log"
    assert webhook_log.is_file()
    webhook_lines = [
        json.loads(line)
        for line in webhook_log.read_text(encoding="utf-8").strip().splitlines()
    ]
    assert any(
        "Dispatched driver arrival" in entry["message"] for entry in webhook_lines
    )

    access_log = system_dir / "access.log"
    assert access_log.is_file()
    access_lines = [
        json.loads(line)
        for line in access_log.read_text(encoding="utf-8").strip().splitlines()
    ]
    assert any("GET /v1/fleet/tasks" in entry["message"] for entry in access_lines)

    org_file = log_dir / "orgs" / "org_alpha_logistics" / f"{date_str}.log"
    assert org_file.is_file()
    org_lines = [
        json.loads(line)
        for line in org_file.read_text(encoding="utf-8").strip().splitlines()
    ]
    assert any(
        "Tenant-specific task assigned" in entry["message"] for entry in org_lines
    )
    assert org_lines[0]["org_id"] == "org_alpha_logistics"


def test_cleanup_old_logs(tmp_path: Path):
    log_dir = tmp_path / "retention_logs"

    now = datetime.now(UTC)
    old_date = (now - timedelta(days=45)).strftime("%Y-%m-%d")
    recent_date = (now - timedelta(days=5)).strftime("%Y-%m-%d")

    # Create old and recent system dirs
    old_system_dir = log_dir / "system" / old_date
    old_system_dir.mkdir(parents=True)
    (old_system_dir / "app.log").write_text("old system data", encoding="utf-8")

    recent_system_dir = log_dir / "system" / recent_date
    recent_system_dir.mkdir(parents=True)
    (recent_system_dir / "app.log").write_text("recent system data", encoding="utf-8")

    # Create old and recent org logs
    org_dir = log_dir / "orgs" / "org_express"
    org_dir.mkdir(parents=True)
    (org_dir / f"{old_date}.log").write_text("old org log", encoding="utf-8")
    (org_dir / f"{recent_date}.log").write_text("recent org log", encoding="utf-8")

    # Run cleanup with 30-day retention
    purged = cleanup_old_logs(log_dir, retention_days=30)
    assert purged >= 2

    # Old system dir deleted, recent preserved
    assert not old_system_dir.exists()
    assert recent_system_dir.exists()
    assert (recent_system_dir / "app.log").is_file()

    # Old org file deleted, recent preserved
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
        access_file = log_dir / "system" / date_str / "access.log"
        assert access_file.is_file()

        lines = [
            json.loads(line)
            for line in access_file.read_text(encoding="utf-8").strip().splitlines()
        ]
        assert any("/health" in line_data["path"] for line_data in lines)
        matching = [
            line_data for line_data in lines if line_data.get("path") == "/health"
        ]
        assert len(matching) > 0
        assert matching[0]["status_code"] == 200
        assert matching[0]["org_id"] == "org_health_check"

        # Also check org-wise log for org_health_check
        org_file = log_dir / "orgs" / "org_health_check" / f"{date_str}.log"
        assert org_file.is_file()
    finally:
        LoggingManager.configure(level=logging.INFO, log_format="text")
