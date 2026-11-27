"""Regression tests for the P1-05/P1-06 security review (findings G2 to G5)."""

import io
import json
import logging
from pathlib import Path

import psutil
import pytest
from django.test import Client

from core import resources, runtime
from core.logging_config import LOG_FILE, configure_logging, shutdown_logging
from core.security_middleware import REJECTIONS, RejectionLog
from ioai_launcher.server import MAX_BODY_BYTES, WAITRESS_OPTIONS


def test_records_without_a_handler_are_not_printed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-OBS-02: finding G2."""
    monkeypatch.setattr(logging, "lastResort", logging.lastResort)
    shutdown_logging(configure_logging(tmp_path))
    stream = io.StringIO()
    monkeypatch.setattr("sys.stderr", stream)
    # A logger outside the tree, so that no pytest capture handler can receive the record.
    orphan = logging.Logger("ioai.test.orphan")
    orphan.error("could not open %s", r"C:\Users\someone\secret.docx")
    assert stream.getvalue() == ""


def test_rejected_requests_leave_a_value_free_security_event(session: runtime.Session, tmp_path: Path) -> None:
    """TEST-OBS-02: finding G3."""
    REJECTIONS.clear()
    handler = configure_logging(tmp_path)
    try:
        response = Client().get(
            "/api/v1/private-name?q=secretquery",
            HTTP_HOST=session.authority,
            HTTP_AUTHORIZATION="Bearer wrong-secret-value",
        )
    finally:
        shutdown_logging(handler)
        REJECTIONS.clear()
    assert response.status_code == 401
    text = (tmp_path / LOG_FILE).read_text(encoding="utf-8")
    events = [json.loads(line) for line in text.splitlines()]
    rejected = [event for event in events if event["event"] == "request_rejected"]
    assert [(event["status"], event["count"]) for event in rejected] == [(401, 1)]
    for secret in ("wrong-secret-value", "secretquery", "private-name", session.token):
        assert secret not in text


def test_rejection_events_are_aggregated_per_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-OBS-02: finding G3, a flood cannot rotate away earlier evidence."""
    emitted: list[tuple[int, int]] = []
    monkeypatch.setattr(
        "core.security_middleware.log_event",
        lambda *_args, **fields: emitted.append((fields["status"], fields["count"])),
    )
    now = [0.0]
    log = RejectionLog(interval=60, clock=lambda: now[0])
    for _ in range(500):
        log.record(401, "0" * 32)
    log.record(403, "0" * 32)
    now[0] = 61
    log.record(401, "0" * 32)
    assert emitted == [(401, 1), (403, 1), (401, 500)]


class _Unreadable:
    def memory_info(self) -> None:
        raise psutil.AccessDenied()


def test_unreadable_counters_are_none_not_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-OBS-01: finding G5."""
    monkeypatch.setattr(psutil.Process, "children", lambda *_args, **_kwargs: [_Unreadable()])
    monkeypatch.setattr(resources, "_cpu_primed", False)
    first = resources.snapshot(tmp_path)
    assert first["children_rss_bytes"] is None
    assert first["child_processes"] == 1
    assert first["cpu_utilization_ratio"] is None
    assert resources.snapshot(tmp_path)["cpu_utilization_ratio"] is not None


def test_server_does_not_spool_bounded_traffic_to_temporary_files() -> None:
    """TEST-LAUNCH-03: finding G4."""
    assert WAITRESS_OPTIONS["inbuf_overflow"] > MAX_BODY_BYTES
    assert WAITRESS_OPTIONS["outbuf_overflow"] > 16 * 1024 * 1024
