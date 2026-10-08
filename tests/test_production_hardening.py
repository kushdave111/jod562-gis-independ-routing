import json
import logging
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.logging import (
    ConsoleFormatter,
    JsonFormatter,
    LoggingManager,
    correlation_id_ctx,
)
from jod562_gis_backend.db.session import engine
from jod562_gis_backend.main import app


@pytest.mark.asyncio
async def test_cors_headers_present():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Pre-flight OPTIONS request
        response = await client.options(
            "/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert response.status_code == 200
        assert "access-control-allow-origin" in response.headers
        assert response.headers["access-control-allow-origin"] in (
            "*",
            "http://localhost:3000",
        )

        # Normal GET with Origin
        response = await client.get(
            "/health",
            headers={"Origin": "http://localhost:3000"},
        )
        assert response.status_code == 200
        assert "access-control-allow-origin" in response.headers


def test_json_formatter_with_correlation_id():
    formatter = JsonFormatter()
    logger = logging.getLogger("test_logger")

    token = correlation_id_ctx.set("req_test_abc123")
    try:
        record = logger.makeRecord(
            name="test_logger",
            level=logging.INFO,
            fn="test_fn",
            lno=42,
            msg="User %s logged in",
            args=("admin",),
            exc_info=None,
        )
        output = formatter.format(record)
        data = json.loads(output)

        assert data["level"] == "INFO"
        assert data["logger"] == "test_logger"
        assert data["message"] == "User admin logged in"
        assert data["request_id"] == "req_test_abc123"
        assert "timestamp" in data
    finally:
        correlation_id_ctx.reset(token)


def test_json_formatter_handles_exceptions():
    formatter = JsonFormatter()
    logger = logging.getLogger("test_logger")

    try:
        raise ValueError("Something went wrong")
    except ValueError:
        import sys

        exc_info = sys.exc_info()
        record = logger.makeRecord(
            name="test_logger",
            level=logging.ERROR,
            fn="test_fn",
            lno=99,
            msg="Failed operation",
            args=(),
            exc_info=exc_info,
        )
        output = formatter.format(record)
        data = json.loads(output)

        assert data["level"] == "ERROR"
        assert data["message"] == "Failed operation"
        assert "exception" in data
        assert "ValueError: Something went wrong" in data["exception"]


def test_logging_manager_configure_json_and_text():
    LoggingManager.configure(level=logging.DEBUG, log_format="json")
    root = logging.getLogger()
    assert len(root.handlers) == 1
    assert isinstance(root.handlers[0].formatter, JsonFormatter)

    LoggingManager.configure(level=logging.INFO, log_format="text")
    assert len(root.handlers) == 1
    assert isinstance(root.handlers[0].formatter, ConsoleFormatter)
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING

    # Test ConsoleFormatter formatting output
    record = logging.LogRecord(
        name="jod562_gis_backend.services.map_tiles",
        level=logging.INFO,
        pathname="map_tiles.py",
        lineno=100,
        msg="Tile served from Martin",
        args=(),
        exc_info=None,
    )
    record.layer = "all"
    record.z = 8
    formatter = ConsoleFormatter()
    formatted = formatter.format(record)
    assert "INFO " in formatted
    assert "[map_tiles]" in formatted
    assert "Tile served from Martin" in formatted
    assert "layer=all" in formatted
    assert "z=8" in formatted

    # Restore default
    LoggingManager.configure(level=settings.LOG_LEVEL, log_format=settings.LOG_FORMAT)


def test_settings_environment_aware_log_format():
    from jod562_gis_backend.core.config import Settings

    dev_settings = Settings(ENVIRONMENT="local", LOG_FORMAT=None)
    assert dev_settings.LOG_FORMAT == "text"

    prod_settings = Settings(ENVIRONMENT="production", LOG_FORMAT=None)
    assert prod_settings.LOG_FORMAT == "json"

    # Explicit override honored
    custom_settings = Settings(ENVIRONMENT="production", LOG_FORMAT="text")
    assert custom_settings.LOG_FORMAT == "text"


def test_database_engine_pool_settings():
    pool = engine.pool
    assert hasattr(pool, "size")
    assert pool.size() == settings.DB_POOL_SIZE
    assert pool._max_overflow == settings.DB_MAX_OVERFLOW
    assert pool._timeout == settings.DB_POOL_TIMEOUT
    assert pool._recycle == settings.DB_POOL_RECYCLE


@pytest.mark.asyncio
async def test_unhandled_exception_logged():
    from fastapi import APIRouter

    test_router = APIRouter()

    @test_router.get("/test-unhandled-crash")
    async def crash_endpoint():
        raise RuntimeError("Fatal simulation crash")

    app.include_router(test_router)

    with patch(
        "jod562_gis_backend.core.exception_handlers.logger.exception"
    ) as mock_log:
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/test-unhandled-crash")
            assert response.status_code == 500
            data = response.json()
            assert data["error"]["code"] == "internal_error"
            assert mock_log.called
            args, kwargs = mock_log.call_args
            assert "Unhandled application error" in args[0]
            assert "request_id" in kwargs["extra"]


def test_settings_cors_origins_parsing():
    from jod562_gis_backend.core.config import Settings

    # Wildcard string
    s1 = Settings(CORS_ORIGINS="*")
    assert s1.CORS_ORIGINS == ["*"]

    # Comma-separated string
    s2 = Settings(CORS_ORIGINS="http://localhost:3000, https://example.com")
    assert s2.CORS_ORIGINS == ["http://localhost:3000", "https://example.com"]

    # JSON-formatted list string
    s3 = Settings(CORS_ORIGINS='["http://localhost:3000", "https://example.com"]')
    assert s3.CORS_ORIGINS == ["http://localhost:3000", "https://example.com"]

    # Native list
    s4 = Settings(CORS_ORIGINS=["http://localhost:3000", "https://example.com"])
    assert s4.CORS_ORIGINS == ["http://localhost:3000", "https://example.com"]


def test_sensitive_credential_redaction():
    from jod562_gis_backend.core.logging import ConsoleFormatter, JsonFormatter

    record = logging.LogRecord(
        name="test_logger",
        level=logging.INFO,
        pathname="test.py",
        lineno=10,
        msg="User authenticated",
        args=(),
        exc_info=None,
    )
    record.api_key = "jod_live_secret_123456"
    record.password = "MySuperSecret123"
    record.short_token = "abc"
    record.normal_field = "safe_value"

    # Test JsonFormatter redaction
    json_formatter = JsonFormatter()
    raw_json = json_formatter.format(record)
    parsed = json.loads(raw_json)
    assert parsed["normal_field"] == "safe_value"
    assert parsed["api_key"] == "jod...456"
    assert parsed["password"] == "MyS...123"
    assert parsed["short_token"] == "***REDACTED***"

    # Test ConsoleFormatter redaction
    console_formatter = ConsoleFormatter()
    raw_console = console_formatter.format(record)
    assert "normal_field=safe_value" in raw_console
    assert "api_key=jod...456" in raw_console
    assert "password=MyS...123" in raw_console
    assert "short_token=***REDACTED***" in raw_console


def test_cli_version_command(capsys):
    from jod562_gis_backend.main import cli

    cli(["version"])
    captured = capsys.readouterr()
    assert "jod562-gis-backend v0.1.0" in captured.out


def test_cli_serve_command():
    from jod562_gis_backend.main import cli

    with patch("uvicorn.run") as mock_run:
        cli(["serve", "--port", "9000", "--host", "127.0.0.1"])
        mock_run.assert_called_once_with(
            "jod562_gis_backend.main:app", host="127.0.0.1", port=9000, reload=False
        )
