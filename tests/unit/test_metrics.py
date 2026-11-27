"""Latency percentiles, bounded labels, query timing and resource snapshot."""

from pathlib import Path
from typing import Any

import psutil
import pytest
from django.db.utils import ConnectionHandler

from core import metrics, resources
from core.db_timing import track_queries


def test_nearest_rank_percentiles() -> None:
    """TEST-OBS-01"""
    values = [float(n) for n in range(1, 101)]
    assert [metrics.percentile(values, p) for p in (0.5, 0.95, 0.99, 1.0)] == [50.0, 95.0, 99.0, 100.0]
    assert metrics.percentile([7.0], 0.99) == 7.0
    for bad_values, fraction in (([], 0.5), ([1.0], 0.0), ([1.0], 1.5)):
        with pytest.raises(ValueError):
            metrics.percentile(bad_values, fraction)


def test_latency_window_is_bounded_in_samples_and_series() -> None:
    """TEST-OBS-01"""
    window = metrics.LatencyWindow(size=10, max_series=3)
    for index in range(100):
        window.add("a", "GET", index / 1000)
    for index in range(50):
        window.add(f"route-{index}", "GET", 0.001)
    summary = window.summary()
    first = next(row for row in summary if row["route"] == "a")
    assert first["count"] == 10 and first["p50_ms"] == 94.0 and first["p99_ms"] == 99.0
    assert len(summary) == 4 and any(row["route"] == metrics.OVERFLOW for row in summary)
    window.clear()
    assert window.summary() == []


def test_labels_are_bounded_and_names_follow_the_contract() -> None:
    """TEST-OBS-01"""
    metrics.record_request(metrics.UNMATCHED, "MADE-UP-METHOD", 404, 0.002, 10)
    text = metrics.exposition().decode()
    assert "MADE-UP-METHOD" not in text and 'method="OTHER"' in text and 'status_class="4xx"' in text
    for name in ("office_http_request_duration_seconds_bucket", "office_http_requests_total",
                 "office_db_query_duration_seconds", "office_db_queries_total"):
        assert name in text
    assert 'le="0.005"' in text and 'le="60.0"' in text


def test_real_sqlite_queries_are_counted_without_keeping_sql(django_db_blocker: Any) -> None:
    """TEST-OBS-01: a private in-memory database; the project has no configured database yet."""
    with django_db_blocker.unblock():
        check_query_tracking()


def check_query_tracking() -> None:
    handler = ConnectionHandler({"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
    connection = handler["default"]
    try:
        with track_queries([connection]) as stats, connection.cursor() as cursor:
            cursor.execute("SELECT %s", ["confidential-parameter"])
            cursor.execute("SELECT 2")
            with pytest.raises(Exception, match="no such table"):
                cursor.execute("SELECT * FROM missing_table")
        assert stats.count == 3 and stats.seconds > 0
        assert set(vars(stats)) == {"count", "seconds"}
        with connection.cursor() as cursor:
            cursor.execute("SELECT 3")
        assert stats.count == 3, "wrapper must be removed on exit"
    finally:
        # Django's close() is a no-op for in-memory databases, so close the driver connection.
        if connection.connection is not None:
            connection.connection.close()
    assert b"confidential-parameter" not in metrics.exposition()


def test_resource_snapshot_reports_real_values(tmp_path: Path) -> None:
    """TEST-OBS-01"""
    # The first CPU sample of a process has no interval and is reported as None (review G5).
    resources.snapshot(tmp_path)
    result = resources.snapshot(tmp_path)
    assert result["backend_rss_bytes"] > 1_000_000
    assert result["disk_free_bytes"] > 0
    assert 0 <= result["cpu_utilization_ratio"] <= 1


def test_unavailable_counters_are_none_not_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-OBS-01"""

    def denied(*_: Any, **__: Any) -> Any:
        raise psutil.AccessDenied()

    monkeypatch.setattr(psutil.Process, "memory_info", denied)
    monkeypatch.setattr(psutil.Process, "children", denied)
    monkeypatch.setattr(psutil, "cpu_percent", denied)
    monkeypatch.setattr(psutil, "disk_usage", denied)
    result = resources.snapshot(tmp_path)
    assert result["backend_rss_bytes"] is None
    assert result["cpu_utilization_ratio"] is None and result["disk_free_bytes"] is None
