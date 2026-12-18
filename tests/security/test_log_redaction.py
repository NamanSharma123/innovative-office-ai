"""Logs must not carry secrets or content, must stay bounded and must survive write failures."""

import errno
import json
import logging
import stat
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core.logging_config import (
    LOG_FILE,
    BoundedFileHandler,
    configure_logging,
    log_event,
    safe_fields,
    shutdown_logging,
)

SECRETS = [
    "Bearer abcDEF123_token-value-000000000000000000000",
    r"C:\Users\someone\Documents\salary 2026.docx",
    "/home/someone/गोपनीय दस्तावेज़.odt",
    "SELECT * FROM licence WHERE key='AAAA-BBBB'",
    "the confidential paragraph of a document",
]


@pytest.fixture
def logs(tmp_path: Path) -> Iterator[Any]:
    previous = logging.getLogger().level
    handler = configure_logging(tmp_path)
    yield lambda: (tmp_path / LOG_FILE).read_text(encoding="utf-8")
    shutdown_logging(handler)
    logging.getLogger().setLevel(previous)


def entries(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines()]


def assert_clean(text: str) -> None:
    lowered = text.lower()
    for fragment in ("bearer", "token-value", "salary", "someone", "licence", "confidential", "गोपनीय", "\\u0917"):
        assert fragment not in lowered, fragment


def test_third_party_messages_arguments_and_exception_text_are_dropped(logs: Any) -> None:
    """TEST-OBS-02"""
    for secret in SECRETS:
        logging.getLogger("waitress").error("failed for %s", secret)
        logging.getLogger("django.request").error(secret)
        logging.getLogger(secret).warning("x")
        try:
            raise ValueError(secret)
        except ValueError:
            logging.getLogger("django.request").exception("Internal Server Error: %s", secret)
    text = logs()
    assert_clean(text)
    parsed = entries(text)
    assert {entry["event"] for entry in parsed} == {"external_log"}
    crash = next(entry for entry in parsed if "error_type" in entry)
    assert crash["error_type"] == "ValueError"
    assert all("/" not in frame and "\\" not in frame for frame in crash["frames"])


def test_own_events_keep_only_allow_listed_well_formed_fields(logs: Any) -> None:
    """TEST-OBS-02"""
    log_event(
        logging.getLogger("ioai.test"), "request_slow", request_id="a" * 32, route="api/v1/health/", method="GET",
        status=200, duration_ms=12.34567, path=SECRETS[1], authorization=SECRETS[0], document=SECRETS[4],
    )
    log_event(logging.getLogger("ioai.test"), SECRETS[4])
    text = logs()
    assert_clean(text)
    first, second = entries(text)
    assert first["route"] == "api/v1/health/" and first["duration_ms"] == 12.346
    assert set(first) == {"ts", "level", "module", "event", "request_id", "route", "method", "status", "duration_ms"}
    assert first["ts"].endswith("+00:00")
    assert second["event"] == "invalid_event"


@pytest.mark.parametrize(
    ("key", "value"),
    [("route", SECRETS[1]), ("route", "a b"), ("method", "DELETE"), ("request_id", SECRETS[0]),
     ("request_id", "g" * 32), ("status", "200"), ("status", True), ("error_code", "Has Space"), ("other", 1)],
)
def test_malformed_field_values_are_rejected(key: str, value: object) -> None:
    """TEST-OBS-02"""
    assert safe_fields({key: value}) == {}


def test_django_request_records_keep_only_the_server_request_id(logs: Any) -> None:
    """TEST-OBS-02"""

    class FakeRequest:
        META = {"ioai.request_id": "b" * 32, "HTTP_AUTHORIZATION": SECRETS[0]}

    logging.getLogger("django.request").error("boom %s", SECRETS[1], extra={"request": FakeRequest()})
    text = logs()
    assert_clean(text)
    assert entries(text)[0]["request_id"] == "b" * 32


def test_uncaught_exceptions_in_threads_are_logged_safely(logs: Any) -> None:
    """TEST-OBS-02"""

    def fail() -> None:
        raise RuntimeError(SECRETS[4])

    thread = threading.Thread(target=fail)
    thread.start()
    thread.join()
    sys.excepthook(RuntimeError, RuntimeError(SECRETS[1]), None)
    text = logs()
    assert_clean(text)
    assert [entry["module"] for entry in entries(text)] == ["ioai.crash", "ioai.crash"]


def test_rotation_keeps_a_bounded_number_of_files(tmp_path: Path) -> None:
    """TEST-OBS-02"""
    handler = configure_logging(tmp_path, max_bytes=1000, file_count=3)
    try:
        for index in range(300):
            log_event(logging.getLogger("ioai.test"), "tick", count=index)
    finally:
        shutdown_logging(handler)
    files = sorted(path.name for path in tmp_path.iterdir())
    assert files == [LOG_FILE, f"{LOG_FILE}.1", f"{LOG_FILE}.2"]
    assert all(path.stat().st_size <= 1100 for path in tmp_path.iterdir())


def test_posix_log_files_are_private_to_the_current_user(tmp_path: Path) -> None:
    """TEST-OBS-02: private log folders also require private files on POSIX systems."""
    handler = configure_logging(tmp_path)
    try:
        log_event(logging.getLogger("ioai.test"), "private_log_check")
    finally:
        shutdown_logging(handler)
    if sys.platform != "win32":
        assert stat.S_IMODE((tmp_path / LOG_FILE).stat().st_mode) == 0o600


def test_disk_full_does_not_raise_or_print_record_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """TEST-OBS-02"""
    handler = configure_logging(tmp_path)

    class FullDisk:
        def write(self, _: str) -> int:
            raise OSError(errno.ENOSPC, "No space left on device")

        def __getattr__(self, name: str) -> Any:
            return lambda *args: 0

    monkeypatch.setattr(handler, "_open", lambda: FullDisk())
    before = BoundedFileHandler.dropped
    try:
        log_event(logging.getLogger("ioai.test"), "tick", route="api/v1/health/")
        logging.getLogger("waitress").error(SECRETS[1])
    finally:
        shutdown_logging(handler)
    assert BoundedFileHandler.dropped == before + 2
    captured = capsys.readouterr()
    assert_clean(captured.out + captured.err)


def test_reconfiguring_does_not_duplicate_handlers(tmp_path: Path) -> None:
    """TEST-OBS-02"""
    configure_logging(tmp_path)
    handler = configure_logging(tmp_path)
    try:
        assert sum(isinstance(h, BoundedFileHandler) for h in logging.getLogger().handlers) == 1
    finally:
        shutdown_logging(handler)
