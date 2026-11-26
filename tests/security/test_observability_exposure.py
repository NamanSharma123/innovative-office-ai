"""Timing and metrics must be visible only to the intended caller."""

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from django.test import Client, override_settings
from django.urls import clear_url_caches, path

from core import metrics, runtime
from core.logging_config import LOG_FILE, configure_logging, shutdown_logging
from core.views import metrics_exposition

ROOT = Path(__file__).resolve().parents[2]


def get(session: runtime.Session, url: str, token: str | None) -> Any:
    headers = {"HTTP_HOST": session.authority}
    if token is not None:
        headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return Client(raise_request_exception=False).get(url, **headers)


def test_server_timing_only_on_authenticated_responses(session: runtime.Session) -> None:
    """TEST-OBS-01"""
    good = get(session, "/api/v1/health/", session.token)
    assert good["Server-Timing"].startswith("app;dur=") and "db;dur=" in good["Server-Timing"]
    assert "Server-Timing" not in get(session, "/api/v1/health/", None)


def test_requests_are_labelled_with_route_templates(session: runtime.Session) -> None:
    """TEST-OBS-01"""
    metrics.LATENCY.clear()
    get(session, "/api/v1/health/?secret=abc", session.token)
    get(session, "/api/v1/private-file-name.docx", session.token)
    get(session, "/api/v1/another-private-name", None)
    routes = {row["route"] for row in metrics.LATENCY.summary()}
    assert routes == {"api/v1/health/", metrics.UNMATCHED}
    assert b"private" not in metrics.exposition()


def test_system_resources_endpoint(session: runtime.Session) -> None:
    """TEST-OBS-01"""
    get(session, "/api/v1/health/", session.token)
    response = get(session, "/api/v1/system/resources/", session.token)
    assert response.status_code == 200
    body = response.json()
    assert body["backend_rss_bytes"] > 0 and body["latency"]
    assert {"route", "method", "count", "p50_ms", "p95_ms", "p99_ms"} == set(body["latency"][0])
    assert get(session, "/api/v1/system/resources/", None).status_code == 401


def test_server_errors_are_logged_with_request_id_only(session: runtime.Session, tmp_path: Path) -> None:
    """TEST-OBS-02"""
    handler = configure_logging(tmp_path)
    try:
        with override_settings(ROOT_URLCONF=__name__):
            response = get(session, "/api/v1/explode-private/", session.token)
    finally:
        shutdown_logging(handler)
    text = (tmp_path / LOG_FILE).read_text(encoding="utf-8")
    assert response.status_code == 500
    request_id = response["X-Request-ID"]
    records = [json.loads(line) for line in text.splitlines()]
    assert any(r.get("request_id") == request_id and r.get("error_type") == "RuntimeError" for r in records)
    assert any(r["event"] == "request_failed" and r["request_id"] == request_id for r in records)
    assert "salary" not in text and session.token not in text and "explode-private" not in json.dumps(
        [r for r in records if r["event"] != "request_failed"]
    )


def test_product_profile_has_no_metrics_route(session: runtime.Session) -> None:
    """TEST-OBS-03"""
    assert get(session, "/metrics", None).status_code == 401
    assert get(session, "/metrics", session.token).status_code == 404


def test_engineering_metrics_need_a_separate_unexpired_credential() -> None:
    """TEST-OBS-03"""
    scrape = runtime.ScrapeCredential(token=runtime.new_token(), expires_at=time.monotonic() + 60)
    session = runtime.Session(port=50124, token=runtime.new_token())
    runtime.configure(session, scrape)
    clear_url_caches()
    try:
        with override_settings(IOAI_METRICS_EXPOSITION=True, ROOT_URLCONF=__name__):
            assert get(session, "/metrics", None).status_code == 401
            assert get(session, "/metrics", session.token).status_code == 401
            allowed = get(session, "/metrics", scrape.token)
            assert allowed.status_code == 200 and b"office_http_requests_total" in allowed.content
            # The scrape credential opens nothing else.
            assert get(session, "/api/v1/system/resources/", scrape.token).status_code == 401
            expired = runtime.ScrapeCredential(token=scrape.token, expires_at=time.monotonic() - 1)
            runtime.configure(session, expired)
            assert get(session, "/metrics", scrape.token).status_code == 401
    finally:
        runtime.configure(None)
        clear_url_caches()


def test_scrape_credential_must_be_short_lived_and_strong() -> None:
    """TEST-OBS-03"""
    with pytest.raises(ValueError):
        runtime.ScrapeCredential(token=runtime.new_token(), expires_at=time.monotonic() + 7200)
    with pytest.raises(ValueError):
        runtime.ScrapeCredential(token="short", expires_at=time.monotonic() + 10)  # noqa: S106


@pytest.mark.parametrize(("profile", "expected"), [("desktop", "False"), ("engineering", "True")])
def test_metrics_route_registration_depends_on_profile(profile: str, expected: str) -> None:
    """TEST-OBS-03"""
    code = (
        "import django,sys;django.setup();from django.urls import get_resolver;"
        "print(any(str(p.pattern)=='metrics' for p in get_resolver().url_patterns))"
    )
    result = subprocess.run(  # noqa: S603 - fixed argument list
        [sys.executable, "-c", code], cwd=ROOT / "apps/backend", capture_output=True, text=True, check=True,
        timeout=60, env={"SYSTEMROOT": r"C:\Windows", "DJANGO_SETTINGS_MODULE": f"config.settings.{profile}"},
    )
    assert result.stdout.strip() == expected


def test_instrumentation_does_not_import_a_metrics_server() -> None:
    """TEST-OBS-03: no listener or remote exporter is used."""
    for source in (ROOT / "apps/backend").rglob("*.py"):
        text = source.read_text(encoding="utf-8")
        for forbidden in ("start_http_server", "push_to_gateway", "start_wsgi_server", "remote_write"):
            assert forbidden not in text, f"{source.name}: {forbidden}"


def explode(_: Any) -> Any:
    raise RuntimeError(r"C:\Users\someone\salary.docx")


urlpatterns = [path("api/v1/explode-private/", explode), path("metrics", metrics_exposition)]
handler500 = "core.errors.server_error"
