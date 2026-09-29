import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

correlation_id_ctx: ContextVar[str | None] = ContextVar(
    "correlation_id_ctx", default=None
)

_STANDARD_LOG_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


_SENSITIVE_KEY_PATTERNS = frozenset(
    {
        "password",
        "secret",
        "token",
        "api_key",
        "apikey",
        "authorization",
        "access_token",
        "refresh_token",
        "private_key",
    }
)


def _sanitize_log_value(key: str, value: Any) -> Any:
    """Mask credentials or sensitive data before writing to log streams."""
    key_lower = key.lower()
    if any(pat in key_lower for pat in _SENSITIVE_KEY_PATTERNS):
        if isinstance(value, str):
            if len(value) >= 8:
                return f"{value[:3]}...{value[-3:]}"
            return "***REDACTED***"
        return "***REDACTED***"
    return value


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter for enterprise observability."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": correlation_id_ctx.get()
            or getattr(record, "request_id", None),
        }

        # Include custom extra fields if provided (with credential redaction)
        for key, value in record.__dict__.items():
            if key not in _STANDARD_LOG_RECORD_ATTRS and key != "request_id":
                sanitized = _sanitize_log_value(key, value)
                try:
                    json.dumps(sanitized)
                    log_entry[key] = sanitized
                except TypeError, OverflowError:
                    log_entry[key] = str(sanitized)

        if record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)
        elif record.exc_text:
            log_entry["exception"] = record.exc_text

        if record.stack_info:
            log_entry["stack_info"] = self.formatStack(record.stack_info)

        return json.dumps(log_entry, default=str)


class ConsoleFormatter(logging.Formatter):
    """Clean, compact console formatter with extra attributes for local development."""

    def format(self, record: logging.LogRecord) -> str:
        time_str = datetime.now(UTC).strftime("%H:%M:%S")
        level_padded = f"{record.levelname:<5}"
        short_name = record.name.split(".")[-1]

        extras = {
            k: _sanitize_log_value(k, v)
            for k, v in record.__dict__.items()
            if k not in _STANDARD_LOG_RECORD_ATTRS and k != "request_id"
        }
        extra_parts = [f"{k}={v}" for k, v in extras.items()]
        extra_str = f" | {' '.join(extra_parts)}" if extra_parts else ""

        req_id = correlation_id_ctx.get() or getattr(record, "request_id", None)
        req_str = f" [{req_id[:8]}]" if req_id else ""

        message = f"[{time_str}] {level_padded} [{short_name}]{req_str} {record.getMessage()}{extra_str}"

        if record.exc_info:
            message += f"\n{self.formatException(record.exc_info)}"
        elif record.exc_text:
            message += f"\n{record.exc_text}"

        return message


class LoggingManager:
    """Class-based manager for application logging configuration."""

    @classmethod
    def configure(
        cls,
        level: int | str = logging.INFO,
        log_format: str = "json",
    ) -> None:
        """Configure structured application logging."""
        root_logger = logging.getLogger()
        root_logger.setLevel(level)

        # Clear existing handlers to prevent duplicate lines
        root_logger.handlers.clear()

        handler = logging.StreamHandler(sys.stdout)
        handler.setLevel(level)

        if log_format.lower() == "json":
            handler.setFormatter(JsonFormatter())
        else:
            handler.setFormatter(ConsoleFormatter())

        root_logger.addHandler(handler)

        # Mute high-frequency HTTP client logs to keep terminals clean & reduce ingestion costs
        is_debug = (isinstance(level, str) and level.upper() == "DEBUG") or (
            isinstance(level, int) and level <= logging.DEBUG
        )
        if not is_debug:
            logging.getLogger("httpx").setLevel(logging.WARNING)
            logging.getLogger("httpcore").setLevel(logging.WARNING)


# Backward-compatible functional alias
configure_logging = LoggingManager.configure

__all__ = [
    "ConsoleFormatter",
    "JsonFormatter",
    "LoggingManager",
    "configure_logging",
    "correlation_id_ctx",
]
