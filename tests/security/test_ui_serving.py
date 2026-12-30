"""The unauthenticated UI shell (SR-05, review F4 and the P1-07 serving requirements)."""

import http.client
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.test import Client

from core import runtime, ui_assets
from core.security_middleware import AUTHENTICATED_KEY
from ioai_launcher.server import LocalServer, StartupError

DIST = Path(__file__).resolve().parents[2] / "apps/frontend/dist"


@pytest.fixture
def bundle(fake_ui: Path) -> Iterator[None]:
    ui_assets.activate(ui_assets.load_bundle(fake_ui))
    yield
    ui_assets.activate(None)


def get(session: runtime.Session, path: str, host: str | None = None, **headers: str) -> Any:
    meta: dict[str, Any] = {"HTTP_HOST": host or session.authority, **headers}
    return Client().get(path, **meta)


@pytest.mark.usefixtures("bundle")
def test_shell_is_public_but_never_authenticated(session: runtime.Session) -> None:
    """TEST-SEC-21"""
    response = get(session, "/")
    assert response.status_code == 200
    assert response["Content-Type"] == "text/html; charset=utf-8"
    assert "script-src 'self'" in response["Content-Security-Policy"]
    assert "unsafe" not in response["Content-Security-Policy"]
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response.wsgi_request.META[AUTHENTICATED_KEY] is False
    assert "Server-Timing" not in response
    assert session.token.encode() not in response.content
    app_path = get(session, "/app")
    assert (app_path.status_code, app_path.content) == (200, response.content)
    assert app_path.wsgi_request.META[AUTHENTICATED_KEY] is False
    slash_path = get(session, "/app/")
    assert (slash_path.status_code, slash_path.content) == (200, response.content)
    script = get(session, "/assets/app.js")
    assert (script.status_code, script["Content-Type"]) == (200, "text/javascript; charset=utf-8")


@pytest.mark.usefixtures("bundle")
@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/health/", "/api/v1/system/resources/", "/metrics", "/index.html", "/assets/", "/assets",
        "/assets/missing.js", "/assets/../index.html", "/assets/..%2F..%2Fsecret.txt", "/assets/..%5Csecret.txt",
        "/assets/app.js/", "/assets/app.js::$DATA", "/assets/APP.JS", "/assets/app.js.", "/assets/con",
        "//assets/app.js", "/secret.txt",
    ],
)
def test_only_exact_shell_paths_skip_authentication(session: runtime.Session, path: str) -> None:
    """TEST-SEC-21: everything outside the allow-list is still denied by default."""
    assert get(session, path).status_code == 401
    authorised = get(session, path, HTTP_AUTHORIZATION=f"Bearer {session.token}")
    assert authorised.status_code == (200 if path.startswith("/api/") else 404)
    assert b"TOP-SECRET" not in authorised.content


@pytest.mark.usefixtures("bundle")
def test_host_origin_and_method_checks_still_protect_the_shell(session: runtime.Session) -> None:
    """TEST-SEC-02, TEST-SEC-03"""
    assert get(session, "/", host="evil.test").status_code == 400
    assert get(session, "/", HTTP_ORIGIN="http://evil.test").status_code == 403
    post = Client().post("/", HTTP_HOST=session.authority, HTTP_ORIGIN=session.origin)
    assert post.status_code == 401
    assert Client().options("/", HTTP_HOST=session.authority).status_code == 405


def test_without_a_bundle_nothing_is_public(session: runtime.Session) -> None:
    """TEST-SEC-01"""
    assert get(session, "/").status_code == 401
    assert get(session, "/", HTTP_AUTHORIZATION=f"Bearer {session.token}").status_code == 404


@pytest.mark.parametrize("name", ["page.php", "source.js.map", "notes.txt", ".env"])
def test_unexpected_build_files_stop_loading(fake_ui: Path, name: str) -> None:
    """TEST-UI-03: source maps and stray files never ship."""
    (fake_ui / "assets" / name).write_text("x", encoding="utf-8")
    with pytest.raises(ui_assets.UiBundleError):
        ui_assets.load_bundle(fake_ui)


def test_folders_junctions_and_limits_are_refused(
    fake_ui: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-SEC-21"""
    monkeypatch.setattr(ui_assets, "MAX_TOTAL_BYTES", 5)
    with pytest.raises(ui_assets.UiBundleError, match="too_large"):
        ui_assets.load_bundle(fake_ui)
    monkeypatch.undo()
    monkeypatch.setattr(ui_assets, "MAX_FILES", 1)
    with pytest.raises(ui_assets.UiBundleError, match="too_many_files"):
        ui_assets.load_bundle(fake_ui)
    monkeypatch.undo()
    (fake_ui / "assets" / "nested.js").mkdir()
    with pytest.raises(ui_assets.UiBundleError):
        ui_assets.load_bundle(fake_ui)
    with pytest.raises(ui_assets.UiBundleError):
        ui_assets.load_bundle(tmp_path / "missing")


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")
def test_a_junction_cannot_bring_outside_files_into_the_bundle(fake_ui: Path, tmp_path: Path) -> None:
    """TEST-SEC-21"""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "stolen.js").write_text("TOP-SECRET", encoding="utf-8")
    linked = tmp_path / "linked-ui"
    linked.mkdir()
    (linked / "index.html").write_text("<!doctype html>", encoding="utf-8")
    result = subprocess.run(  # noqa: S603 - fixed arguments, test-created paths
        ["cmd.exe", "/c", "mklink", "/J", str(linked / "assets"), str(outside)],  # noqa: S607
        capture_output=True, check=False,
    )
    assert result.returncode == 0
    with pytest.raises(ui_assets.UiBundleError, match="linked"):
        ui_assets.load_bundle(linked)


def test_server_serves_the_shell_and_revokes_it_on_stop(fake_ui: Path, tmp_path: Path) -> None:
    """TEST-UI-03 over a real socket."""
    server = LocalServer(tmp_path / "data", ui_directory=fake_ui)
    session = server.start()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", session.port, timeout=5)
        connection.request("GET", "/assets/app.js")
        response = connection.getresponse()
        assert (response.status, response.read()) == (200, b"export {};\n")
        assert response.headers["Content-Type"] == "text/javascript; charset=utf-8"
        connection.close()
        assert server.ui_file_count == 2
    finally:
        assert server.stop()
    assert ui_assets.lookup("/") is None


def test_a_broken_build_stops_startup_with_a_safe_code(tmp_path: Path) -> None:
    """TEST-LAUNCH-06"""
    server = LocalServer(tmp_path / "data", ui_directory=tmp_path / "nothing")
    with pytest.raises(StartupError) as error:
        server.start()
    assert error.value.code == "ui_unavailable"
    assert runtime.current() is None


def test_real_build_is_loadable_and_compatible_with_the_policy() -> None:
    """TEST-UI-03: no inline script or style, no eval, no source maps, no remote loads in the markup."""
    if not (DIST / "index.html").is_file():
        pytest.skip("NOT RUN: build the frontend first")
    built = ui_assets.load_bundle(DIST)
    html = built["/"].content.decode()
    assert not re.search(r"<style|\sstyle=|\son[a-z]+=", html)
    assert all("src=" in tag for tag in re.findall(r"<script[^>]*>", html))
    for url in re.findall(r'(?:src|href)="([^"]+)"', html):
        # "data:," is the deliberately empty icon.
        assert url in built or url == "data:,", url
    for url, asset in built.items():
        if url.endswith((".png", ".woff2")):
            continue  # pictures and fonts are not text; the loader allows no other binary type
        text = asset.content.decode()
        assert "sourceMappingURL" not in text, url
        if url.endswith(".css"):
            # Everything a stylesheet loads is part of this build: no remote fonts or pictures.
            for target in re.findall(r"""url\(\s*['"]?([^'")]+)""", text):
                assert target in built or target.startswith("data:"), target
        if url.endswith(".js"):
            assert not re.search(r"\beval\(|\bnew Function\(", text), url


@pytest.mark.parametrize("payload", [
    b'<link href="//cdn.invalid/a.css">', b'url(https://example.invalid/font)',
    b'fetch("https://example.invalid")', b'new WebSocket("wss://example.invalid")',
])
def test_remote_asset_rejected_at_startup(fake_ui: Path, payload: bytes) -> None:
    (fake_ui / "assets/app.js").write_bytes(payload)
    with pytest.raises(ui_assets.UiBundleError, match="remote_resource"):
        ui_assets.load_bundle(fake_ui)


def test_incomplete_entry_rejected_at_startup(fake_ui: Path) -> None:
    (fake_ui / "assets/app.js").unlink()
    with pytest.raises(ui_assets.UiBundleError, match="missing_entry_asset"):
        ui_assets.load_bundle(fake_ui)
