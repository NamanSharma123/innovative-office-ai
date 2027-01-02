"""Local structured logging that is redacted by construction (V3-DEBUG, SR-14).

Only fixed event codes and allow-listed, type-checked fields are written. Messages, arguments and
exception text from any logger are discarded, because they can carry paths, document text, SQL or tokens.
Nothing is ever sent anywhere.
"""

import json
import logging
import re
import sys
import threading
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Any

LOG_FILE = "app.log"
MAX_BYTES = 5 * 1024 * 1024
FILE_COUNT = 5
MAX_FRAMES = 12
EXTRA_KEY = "ioai_fields"

_CODE = re.compile(r"[a-z0-9_.]{1,64}")
_NUMBER_FIELDS = frozenset({
    "status", "duration_ms", "db_ms", "db_queries", "response_bytes", "count", "port",
    # editor start-up phases in milliseconds, the number of open documents and a retry counter (no names, no paths)
    "editor_ms", "agent_ms", "document_ms", "placed_ms", "documents", "attempt",
})
_TEXT_FIELDS = {
    "request_id": re.compile(r"[0-9a-f]{32}"),
    "route": re.compile(r"unmatched|[A-Za-z0-9_\-/<>:]{0,128}"),
    "method": re.compile(r"GET|HEAD|POST|OTHER"),
    "error_code": _CODE,
    "kind": re.compile(r"writer|sheets|slides"),
    "origin": re.compile(r"new|opened"),
}


def safe_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """Keep only known fields whose values have the expected shape."""
    result: dict[str, Any] = {}
    for key, value in fields.items():
        if key in _NUMBER_FIELDS:
            if isinstance(value, int | float) and not isinstance(value, bool):
                result[key] = round(value, 3) if isinstance(value, float) else value
        elif key in _TEXT_FIELDS and isinstance(value, str) and _TEXT_FIELDS[key].fullmatch(value):
            result[key] = value
    return result


def _frames(trace: TracebackType | None) -> list[str]:
    """Code locations only: file name without directories, function and line."""
    frames: list[str] = []
    while trace is not None:
        code = trace.tb_frame.f_code
        name = code.co_filename.replace("\\", "/").rsplit("/", 1)[-1]
        frames.append(f"{name}:{code.co_name}:{trace.tb_lineno}")
        trace = trace.tb_next
    return frames[-MAX_FRAMES:]


class SafeJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        own = getattr(record, EXTRA_KEY, None)
        event = record.msg if own is not None and isinstance(record.msg, str) else "external_log"
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "module": record.name if re.fullmatch(r"[A-Za-z0-9_.]{1,64}", record.name) else "other",
            "event": event if _CODE.fullmatch(event) else "invalid_event",
        }
        entry.update(safe_fields(own or {}))
        # django.request attaches the request object; only its server-generated ID is taken.
        meta = getattr(getattr(record, "request", None), "META", None)
        if isinstance(meta, dict):
            entry.update(safe_fields({"request_id": meta.get("ioai.request_id")}))
        if record.exc_info and record.exc_info[0] is not None:
            entry["error_type"] = record.exc_info[0].__name__
            entry["frames"] = _frames(record.exc_info[2])
        return json.dumps(entry, ensure_ascii=True, separators=(",", ":"))


class BoundedFileHandler(RotatingFileHandler):
    """A logging failure (disk full, locked file) never breaks the application or prints record content."""

    dropped = 0

    def _open(self) -> Any:
        stream = super()._open()
        if sys.platform != "win32":
            # POSIX private directories protect contents from traversal; keep log files private as well.
            Path(self.baseFilename).chmod(0o600)
        return stream

    def handleError(self, record: logging.LogRecord) -> None:
        type(self).dropped += 1


def log_event(
    logger: logging.Logger, event: str, level: int = logging.INFO, *, exc_info: bool = False, **fields: Any
) -> None:
    logger.log(level, event, exc_info=exc_info, extra={EXTRA_KEY: fields})


def show_problems() -> None:
    """For checks: prints warnings and errors, redacted like the log file, to the error output."""
    handler = logging.StreamHandler()
    handler.setLevel(logging.WARNING)
    handler.setFormatter(SafeJsonFormatter())
    logging.getLogger().addHandler(handler)


def _log_uncaught(kind: type[BaseException], value: BaseException, trace: TracebackType | None) -> None:
    logging.getLogger("ioai.crash").critical("uncaught_exception", exc_info=(kind, value, trace), extra={EXTRA_KEY: {}})


def _log_uncaught_thread(args: threading.ExceptHookArgs) -> None:
    if args.exc_value is not None:
        _log_uncaught(args.exc_type, args.exc_value, args.exc_traceback)


def silence_unconfigured_logging() -> None:
    """Review G2: without a handler, Python prints unredacted messages to stderr through `lastResort`."""
    logging.lastResort = logging.NullHandler()


def configure_logging(directory: Path, max_bytes: int = MAX_BYTES, file_count: int = FILE_COUNT) -> BoundedFileHandler:
    """Route every logger to bounded local files. Returns the handler so that the caller can close it."""
    silence_unconfigured_logging()
    directory.mkdir(parents=True, exist_ok=True)
    handler = BoundedFileHandler(
        directory / LOG_FILE, maxBytes=max_bytes, backupCount=file_count - 1, encoding="utf-8", delay=True
    )
    handler.setFormatter(SafeJsonFormatter())
    root = logging.getLogger()
    for existing in list(root.handlers):
        if isinstance(existing, BoundedFileHandler):
            root.removeHandler(existing)
            existing.close()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    for name in ("django", "django.request", "django.security", "waitress", "pywebview"):
        child = logging.getLogger(name)
        child.handlers.clear()
        child.propagate = True
    logging.captureWarnings(True)
    sys.excepthook = _log_uncaught
    threading.excepthook = _log_uncaught_thread
    return handler


def shutdown_logging(handler: BoundedFileHandler) -> None:
    logging.getLogger().removeHandler(handler)
    handler.close()
    logging.captureWarnings(False)
    sys.excepthook = sys.__excepthook__
    threading.excepthook = threading.__excepthook__
