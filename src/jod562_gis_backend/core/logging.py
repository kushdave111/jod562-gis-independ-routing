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

        # Include custom extra fields if provided
        for key, value in record.__dict__.items():
            if key not in _STANDARD_LOG_RECORD_ATTRS and key != "request_id":
                try:
                    json.dumps(value)
                    log_entry[key] = value
                except TypeError, OverflowError:
                    log_entry[key] = str(value)

        if record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)
        elif record.exc_text:
            log_entry["exception"] = record.exc_text

        if record.stack_info:
            log_entry["stack_info"] = self.formatStack(record.stack_info)

        return json.dumps(log_entry, default=str)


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
            handler.setFormatter(
                logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
            )

        root_logger.addHandler(handler)


# Backward-compatible functional alias
configure_logging = LoggingManager.configure

__all__ = [
    "JsonFormatter",
    "LoggingManager",
    "configure_logging",
    "correlation_id_ctx",
]
