"""API contract: health response, error shape and the committed OpenAPI schema."""

import os
import subprocess
import sys
from pathlib import Path

from django.test import Client

from core import __version__, runtime
from core.errors import MESSAGES, error_body

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "docs/api/openapi.yaml"


def authorized(session: runtime.Session) -> dict[str, str]:
    return {"HTTP_HOST": session.authority, "HTTP_AUTHORIZATION": f"Bearer {session.token}"}


def test_health_reports_versions(session: runtime.Session) -> None:
    """TEST-API-01"""
    response = Client().get("/api/v1/health/", **authorized(session))
    assert response.status_code == 200
    body = response.json()
    assert body.pop("build")  # which source this is: "development (...)" when run from source
    assert body == {"status": "ok", "version": __version__, "api_version": "v1"}
    assert response["Content-Type"] == "application/json"


def test_unknown_route_and_format_use_error_shape(session: runtime.Session) -> None:
    """TEST-API-02"""
    missing = Client().get("/api/v1/nope/", **authorized(session))
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"
    html = Client().get("/api/v1/health/", HTTP_ACCEPT="text/html", **authorized(session))
    assert html.status_code == 406 and html.json()["code"] == "not_acceptable"
    assert set(html.json()) == {"code", "message", "request_id"}


def test_request_ids_are_server_generated(session: runtime.Session) -> None:
    """TEST-API-02"""
    ids = {
        Client().get("/api/v1/health/", HTTP_X_REQUEST_ID="chosen-by-client", **authorized(session))["X-Request-ID"]
        for _ in range(3)
    }
    assert len(ids) == 3 and "chosen-by-client" not in ids


def test_every_error_status_has_a_distinct_code() -> None:
    """TEST-API-02"""
    assert len({code for code, _ in MESSAGES.values()}) == len(MESSAGES)
    assert error_body(418, "r")["code"] == "error"


def test_openapi_schema_is_current_and_valid(tmp_path: Path) -> None:
    """TEST-API-03"""
    generated = tmp_path / "openapi.yaml"
    environment = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.schema"}
    subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [sys.executable, str(ROOT / "apps/backend/manage.py"), "spectacular", "--validate", "--fail-on-warn",
         "--file", str(generated)],
        cwd=ROOT / "apps/backend", env=environment, check=True, capture_output=True, timeout=60,
    )
    text = generated.read_text(encoding="utf-8")
    assert "/api/v1/health/" in text and "launchToken" in text
    assert SCHEMA.read_text(encoding="utf-8") == text, "regenerate docs/api/openapi.yaml (see README)"
