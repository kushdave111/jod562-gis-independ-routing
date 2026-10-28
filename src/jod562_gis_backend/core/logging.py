import json
import logging
import re
import shutil
import sys
import threading
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

correlation_id_ctx: ContextVar[str | None] = ContextVar(
    "correlation_id_ctx", default=None
)
org_id_ctx: ContextVar[str | None] = ContextVar("org_id_ctx", default=None)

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
        "org_id",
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


_ANSI_RESET = "\033[0m"
_ANSI_BOLD = "\033[1m"
_ANSI_DIM = "\033[2m"
_ANSI_RED = "\033[31m"
_ANSI_GREEN = "\033[32m"
_ANSI_YELLOW = "\033[33m"
_ANSI_BLUE = "\033[34m"
_ANSI_MAGENTA = "\033[35m"
_ANSI_CYAN = "\033[36m"
_ANSI_WHITE = "\033[37m"
_ANSI_BRIGHT_RED = "\033[91m"
_ANSI_BRIGHT_BLACK = "\033[90m"

_LEVEL_COLORS = {
    "DEBUG": _ANSI_CYAN,
    "INFO": _ANSI_GREEN,
    "WARNING": _ANSI_YELLOW,
    "ERROR": _ANSI_RED,
    "CRITICAL": f"{_ANSI_BOLD}{_ANSI_BRIGHT_RED}",
}


def _colorize_status_code(status_code: int | str) -> str:
    try:
        sc = int(status_code)
        if 200 <= sc < 300:
            return f"{_ANSI_GREEN}{sc}{_ANSI_RESET}"
        elif 300 <= sc < 400:
            return f"{_ANSI_CYAN}{sc}{_ANSI_RESET}"
        elif 400 <= sc < 500:
            return f"{_ANSI_YELLOW}{sc}{_ANSI_RESET}"
        elif sc >= 500:
            return f"{_ANSI_RED}{sc}{_ANSI_RESET}"
    except ValueError, TypeError:
        pass
    return str(status_code)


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
            "org_id": org_id_ctx.get() or getattr(record, "org_id", None),
        }

        # Include custom extra fields if provided (with credential redaction)
        for key, value in record.__dict__.items():
            if key not in _STANDARD_LOG_RECORD_ATTRS and key not in (
                "request_id",
                "org_id",
            ):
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


class ReadableTextFormatter(logging.Formatter):
    """Django-style readable text formatter for log files (plain text, no ANSI escape codes)."""

    def format(self, record: logging.LogRecord) -> str:
        time_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
        level_padded = f"{record.levelname:<5}"
        short_name = record.name.split(".")[-1]

        extras = {
            k: _sanitize_log_value(k, v)
            for k, v in record.__dict__.items()
            if k not in _STANDARD_LOG_RECORD_ATTRS and k not in ("request_id", "org_id")
        }
        extra_parts = [f"{k}={v}" for k, v in extras.items()]
        extra_str = f" | {' '.join(extra_parts)}" if extra_parts else ""

        req_id = correlation_id_ctx.get() or getattr(record, "request_id", None)
        req_str = f" [req:{req_id[:8]}]" if req_id else ""

        org_id = org_id_ctx.get() or getattr(record, "org_id", None)
        org_str = f" [org:{org_id}]" if org_id else ""

        message = f"[{time_str}] [{level_padded}] [{short_name}]{req_str}{org_str} {record.getMessage()}{extra_str}"

        if record.exc_info:
            message += f"\n{self.formatException(record.exc_info)}"
        elif record.exc_text:
            message += f"\n{record.exc_text}"

        if record.stack_info:
            message += f"\n{self.formatStack(record.stack_info)}"

        return message


class ConsoleFormatter(logging.Formatter):
    """Django-style colorized, readable console formatter for terminal observability."""

    def __init__(self, use_colors: bool = True) -> None:
        super().__init__()
        self.use_colors = use_colors

    def format(self, record: logging.LogRecord) -> str:
        time_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
        level_padded = f"{record.levelname:<5}"
        short_name = record.name.split(".")[-1]

        extras = {
            k: _sanitize_log_value(k, v)
            for k, v in record.__dict__.items()
            if k not in _STANDARD_LOG_RECORD_ATTRS and k not in ("request_id", "org_id")
        }
        extra_parts = [f"{k}={v}" for k, v in extras.items()]
        extra_str = f" | {' '.join(extra_parts)}" if extra_parts else ""

        req_id = correlation_id_ctx.get() or getattr(record, "request_id", None)
        req_str = f" [req:{req_id[:8]}]" if req_id else ""

        org_id = org_id_ctx.get() or getattr(record, "org_id", None)
        org_str = f" [org:{org_id}]" if org_id else ""

        msg_body = record.getMessage()

        if self.use_colors:
            lvl_color = _LEVEL_COLORS.get(record.levelname, "")
            color_level = f"{lvl_color}{level_padded}{_ANSI_RESET}"
            color_time = f"{_ANSI_BRIGHT_BLACK}[{time_str}]{_ANSI_RESET}"
            color_name = f"{_ANSI_BLUE}[{short_name}]{_ANSI_RESET}"
            color_req = (
                f" {_ANSI_CYAN}[req:{req_id[:8]}]{_ANSI_RESET}" if req_id else ""
            )
            color_org = f" {_ANSI_MAGENTA}[org:{org_id}]{_ANSI_RESET}" if org_id else ""

            # Highlight status codes if access log
            if getattr(record, "is_access_log", False) or "status_code" in extras:
                status_code = extras.get("status_code")
                if status_code:
                    status_str = str(status_code)
                    if status_str in msg_body:
                        colored_status = _colorize_status_code(status_code)
                        msg_body = msg_body.replace(
                            f" {status_str} ", f" {colored_status} ", 1
                        )

            message = f"{color_time} [{color_level}] {color_name}{color_req}{color_org} {msg_body}{_ANSI_BRIGHT_BLACK}{extra_str}{_ANSI_RESET}"
        else:
            message = f"[{time_str}] [{level_padded}] [{short_name}]{req_str}{org_str} {msg_body}{extra_str}"

        if record.exc_info:
            message += f"\n{self.formatException(record.exc_info)}"
        elif record.exc_text:
            message += f"\n{record.exc_text}"

        if record.stack_info:
            message += f"\n{self.formatStack(record.stack_info)}"

        return message


class DateFolderLogHandler(logging.Handler):
    """Dispatches log records to date-wise folders and categorized files:
    logs/YYYY-MM-DD/system/app.log (Readable text)
    logs/YYYY-MM-DD/system/error.log (Structured JSON for alerts & debugging)
    logs/YYYY-MM-DD/system/scheduler.log (Readable text)
    logs/YYYY-MM-DD/system/webhook.log (Readable text)
    logs/YYYY-MM-DD/system/access.log (Readable text)
    logs/YYYY-MM-DD/orgs/{org_id}.log (Readable text per-tenant)
    """

    def __init__(
        self,
        base_dir: str | Path = "logs",
        max_bytes: int = 50 * 1024 * 1024,
        backup_count: int = 5,
        file_format: str = "hybrid",
    ) -> None:
        super().__init__()
        self.base_dir = Path(base_dir).resolve()
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.file_format = file_format.lower()
        self.json_formatter = JsonFormatter()
        self.text_formatter = ReadableTextFormatter()
        self._handlers: dict[str, RotatingFileHandler] = {}
        self._lock = threading.Lock()
        self._current_date: str = ""

    def _evict_old_handlers(self, current_date: str) -> None:
        to_remove: list[str] = []
        for path_str, handler in self._handlers.items():
            if current_date not in path_str:
                try:
                    handler.close()
                except Exception:
                    pass
                to_remove.append(path_str)
        for p in to_remove:
            self._handlers.pop(p, None)

    def _get_or_create_handler(
        self, file_path: Path, current_date: str
    ) -> RotatingFileHandler:
        key = str(file_path)
        with self._lock:
            if self._current_date != current_date:
                self._evict_old_handlers(current_date)
                self._current_date = current_date

            handler = self._handlers.get(key)
            if handler is None:
                file_path.parent.mkdir(parents=True, exist_ok=True)
                handler = RotatingFileHandler(
                    file_path,
                    maxBytes=self.max_bytes,
                    backupCount=self.backup_count,
                    encoding="utf-8",
                )
                if self.file_format == "json":
                    handler.setFormatter(self.json_formatter)
                elif self.file_format == "text":
                    handler.setFormatter(self.text_formatter)
                else:  # "hybrid" default
                    if file_path.name == "error.log" or file_path.suffix == ".jsonl":
                        handler.setFormatter(self.json_formatter)
                    else:
                        handler.setFormatter(self.text_formatter)

                self._handlers[key] = handler
            return handler

    def _get_target_paths(self, record: logging.LogRecord, date_str: str) -> list[Path]:
        date_dir = self.base_dir / date_str
        system_dir = date_dir / "system"
        targets: list[Path] = [system_dir / "app.log"]

        # 1. Error log for warnings, errors, and critical exceptions
        if record.levelno >= logging.WARNING:
            targets.append(system_dir / "error.log")

        rec_name = record.name.lower()

        # 2. Scheduler & background worker log
        if (
            "scheduler" in rec_name
            or "usage_reconciliation" in rec_name
            or "usage_batch" in rec_name
            or "usage_counter" in rec_name
            or "key_replicator" in rec_name
            or getattr(record, "is_scheduler_log", False)
        ):
            targets.append(system_dir / "scheduler.log")

        # 3. Webhook & billing sync log
        if (
            "webhook" in rec_name
            or "usage_tracking" in rec_name
            or getattr(record, "is_webhook_log", False)
        ):
            targets.append(system_dir / "webhook.log")

        # 4. HTTP access log
        if "access" in rec_name or getattr(record, "is_access_log", False):
            targets.append(system_dir / "access.log")

        # 5. Organization-specific log
        org_id = org_id_ctx.get() or getattr(record, "org_id", None)
        if org_id:
            safe_org_id = re.sub(r"[^a-zA-Z0-9_\-]", "", str(org_id))
            if safe_org_id:
                targets.append(date_dir / "orgs" / f"{safe_org_id}.log")

        return targets

    def emit(self, record: logging.LogRecord) -> None:
        try:
            date_str = datetime.now(UTC).strftime("%Y-%m-%d")
            targets = self._get_target_paths(record, date_str)
            for target in targets:
                handler = self._get_or_create_handler(target, date_str)
                handler.emit(record)
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        with self._lock:
            for handler in self._handlers.values():
                try:
                    handler.close()
                except Exception:
                    pass
            self._handlers.clear()
        super().close()


def cleanup_old_logs(log_dir: str | Path = "logs", retention_days: int = 30) -> int:
    """Purge date folders in logs/YYYY-MM-DD/ older than retention_days.
    Also cleans up any lingering legacy directories (logs/system/YYYY-MM-DD and logs/orgs/).
    Returns the total number of deleted files and directories.
    """
    base_path = Path(log_dir)
    if not base_path.exists():
        return 0

    cutoff_date = (datetime.now(UTC) - timedelta(days=retention_days)).date()
    deleted_count = 0

    # 1. Clean date folders: logs/YYYY-MM-DD/
    for item in base_path.iterdir():
        if item.is_dir() and re.match(r"^\d{4}-\d{2}-\d{2}$", item.name):
            try:
                folder_date = datetime.strptime(item.name, "%Y-%m-%d").date()
                if folder_date < cutoff_date:
                    shutil.rmtree(item, ignore_errors=True)
                    deleted_count += 1
            except ValueError:
                pass

    # 2. Backward compatibility: clean legacy system date folders: logs/system/YYYY-MM-DD
    system_dir = base_path / "system"
    if system_dir.is_dir():
        for item in system_dir.iterdir():
            if item.is_dir():
                try:
                    folder_date = datetime.strptime(item.name, "%Y-%m-%d").date()
                    if folder_date < cutoff_date:
                        shutil.rmtree(item, ignore_errors=True)
                        deleted_count += 1
                except ValueError:
                    pass
        try:
            if not any(system_dir.iterdir()):
                system_dir.rmdir()
        except OSError:
            pass

    # 3. Backward compatibility: clean legacy org date files: logs/orgs/{org_id}/YYYY-MM-DD*.log
    orgs_dir = base_path / "orgs"
    if orgs_dir.is_dir():
        for org_folder in orgs_dir.iterdir():
            if org_folder.is_dir():
                for log_file in org_folder.iterdir():
                    if log_file.is_file() and log_file.name.endswith(".log"):
                        date_prefix = log_file.name[:10]
                        try:
                            file_date = datetime.strptime(
                                date_prefix, "%Y-%m-%d"
                            ).date()
                            if file_date < cutoff_date:
                                log_file.unlink(missing_ok=True)
                                deleted_count += 1
                        except ValueError:
                            pass
                try:
                    if not any(org_folder.iterdir()):
                        org_folder.rmdir()
                except OSError:
                    pass
        try:
            if not any(orgs_dir.iterdir()):
                orgs_dir.rmdir()
        except OSError:
            pass

    return deleted_count


class LoggingManager:
    """Class-based manager for application logging configuration."""

    _file_handler: DateFolderLogHandler | None = None

    @classmethod
    def configure(
        cls,
        level: int | str = logging.INFO,
        log_format: str = "text",
        file_logging_enabled: bool = False,
        log_dir: str | Path = "logs",
        retention_days: int = 30,
        max_bytes: int = 50 * 1024 * 1024,
        backup_count: int = 5,
        file_format: str = "hybrid",
    ) -> None:
        """Configure structured application logging with console and date-wise file handlers."""
        root_logger = logging.getLogger()
        root_logger.setLevel(level)

        # Close and release existing file handler if reconfiguring
        if cls._file_handler is not None:
            cls._file_handler.close()
            cls._file_handler = None

        # Clear existing handlers to prevent duplicate lines
        root_logger.handlers.clear()

        # 1. Console handler (always root_logger.handlers[0] for backward compatibility)
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)

        if str(log_format).lower() == "json":
            console_handler.setFormatter(JsonFormatter())
        else:
            console_handler.setFormatter(ConsoleFormatter())

        root_logger.addHandler(console_handler)

        # 2. Date-wise & Org-wise File Logging Handler
        if file_logging_enabled:
            cls._file_handler = DateFolderLogHandler(
                base_dir=log_dir,
                max_bytes=max_bytes,
                backup_count=backup_count,
                file_format=file_format,
            )
            cls._file_handler.setLevel(level)
            root_logger.addHandler(cls._file_handler)

        # Route Uvicorn loggers to root logger handlers
        for uvicorn_name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
            u_logger = logging.getLogger(uvicorn_name)
            u_logger.handlers.clear()
            u_logger.propagate = True

        # Mute high-frequency HTTP client logs to keep terminals clean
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
    "DateFolderLogHandler",
    "JsonFormatter",
    "LoggingManager",
    "ReadableTextFormatter",
    "cleanup_old_logs",
    "configure_logging",
    "correlation_id_ctx",
    "org_id_ctx",
]
