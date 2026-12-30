"""The real launcher over real sockets and processes."""

import contextlib
import http.client
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import psutil
import pytest
from django.test import override_settings

from core import runtime
from core.logging_config import LOG_FILE, BoundedFileHandler
from ioai_launcher import server as launcher
from ioai_launcher.__main__ import main
from ioai_launcher.server import LocalServer, StartupError, bind_loopback_socket

ROOT = Path(__file__).resolve().parents[2]
HEALTH = "/api/v1/health/"
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows-specific behaviour")


@pytest.fixture
def running(tmp_path: Path) -> Iterator[LocalServer]:
    server = LocalServer(tmp_path)
    server.start()
    try:
        yield server
    finally:
        assert server.stop(), "server did not stop cleanly"


def raw(port: int, payload: bytes, timeout: float = 10) -> bytes:
    """Sends exact bytes; reads until the server closes or one complete response has arrived."""
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as client:
        # The server may reject and close before the whole body is sent.
        with contextlib.suppress(OSError):
            client.sendall(payload)
        received = b""
        while True:
            try:
                chunk = client.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            received += chunk
        return received


def request_bytes(session: runtime.Session, headers: list[str], method: str = "GET", body: bytes = b"") -> bytes:
    lines = [f"{method} {HEALTH} HTTP/1.1", *headers, "Connection: close", "", ""]
    return "\r\n".join(lines).encode("latin-1") + body


def standard(session: runtime.Session) -> list[str]:
    return [f"Host: {session.authority}", f"Authorization: Bearer {session.token}"]


def status_of(response: bytes) -> int:
    return int(response.split(b" ", 2)[1])


def port_is_closed(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3):
            return False
    except OSError:
        return True


def test_ready_server_is_authenticated(running: LocalServer) -> None:
    """TEST-LAUNCH-01"""
    session = running.session
    assert session is not None and runtime.current() is session
    ok = raw(session.port, request_bytes(session, standard(session)))
    assert status_of(ok) == 200 and b'"status":"ok"' in ok
    assert status_of(raw(session.port, request_bytes(session, [f"Host: {session.authority}"]))) == 401
    assert running.startup_seconds is not None and 0 < running.startup_seconds < 15


def test_listens_on_loopback_only(running: LocalServer) -> None:
    """TEST-LAUNCH-01: SR-04."""
    assert running.session is not None
    port = running.session.port
    listeners = [c for c in psutil.Process().net_connections(kind="inet")
                 if c.status == psutil.CONN_LISTEN and c.laddr.port == port]
    assert [c.laddr.ip for c in listeners] == ["127.0.0.1"]
    for addresses in psutil.net_if_addrs().values():
        for address in addresses:
            if address.family == socket.AF_INET and not address.address.startswith(("127.", "169.254.")):
                with pytest.raises(OSError), socket.create_connection((address.address, port), timeout=1):
                    pass


@windows_only
def test_port_cannot_be_hijacked(running: LocalServer) -> None:
    """TEST-LAUNCH-02: review finding F2."""
    assert running.session is not None
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as attacker:
        attacker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            attacker.bind(("127.0.0.1", running.session.port))


@windows_only
def test_hijack_probe_is_meaningful_without_exclusive_use() -> None:
    """TEST-LAUNCH-02: control showing the attack the exclusive option prevents."""
    with socket.socket() as victim, socket.socket() as attacker:
        victim.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        victim.bind(("127.0.0.1", 0))
        victim.listen()
        attacker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        attacker.bind(victim.getsockname())


@pytest.mark.parametrize("kind", ["declared", "chunked"])
def test_oversized_bodies_are_refused_by_the_server(running: LocalServer, kind: str) -> None:
    """TEST-LAUNCH-03: review finding F1, without a token."""
    session = running.session
    assert session is not None
    # The client sends nothing the server will leave unread: otherwise Windows may answer the server's close
    # with a TCP reset that discards the 413 before the client reads it (seen intermittently).
    headers = [f"Host: {session.authority}", f"Origin: {session.origin}"]
    if kind == "declared":
        # Refused from the header alone, before any body arrives.
        payload = request_bytes(session, [*headers, f"Content-Length: {1024 * 1024 + 200_000}"], "POST")
    else:
        # A chunk announced above the limit; exactly the limit is sent, framing included.
        prefix = f"{1024 * 1024 + 1:x}\r\n".encode()
        body = prefix + b"x" * (1024 * 1024 - len(prefix))
        payload = request_bytes(session, [*headers, "Transfer-Encoding: chunked"], "POST", body)
    assert status_of(raw(session.port, payload)) == 413


def test_oversized_headers_are_refused(running: LocalServer) -> None:
    """TEST-LAUNCH-03"""
    session = running.session
    assert session is not None
    # Waitress refuses once the count reaches the limit. Sending exactly that leaves nothing unread (see below).
    head = "\r\n".join([f"GET {HEALTH} HTTP/1.1", *standard(session), "X-Large: "]).encode("latin-1")
    response = raw(session.port, head + b"a" * (16 * 1024 - len(head)))
    assert status_of(response) in {400, 431}


def test_server_limits_are_applied(running: LocalServer) -> None:
    """TEST-LAUNCH-03"""
    adjustments = running._server.adj
    assert adjustments.max_request_body_size == 1024 * 1024
    assert adjustments.max_request_header_size == 16 * 1024
    assert adjustments.inbuf_overflow > adjustments.max_request_body_size
    assert (adjustments.connection_limit, adjustments.threads, adjustments.channel_timeout) == (64, 4, 30)
    assert adjustments.expose_tracebacks is False


def test_no_server_identity_header(running: LocalServer) -> None:
    """TEST-LAUNCH-04: review finding F6."""
    session = running.session
    assert session is not None
    responses = [
        raw(session.port, request_bytes(session, standard(session))),
        raw(session.port, request_bytes(session, [f"Host: {session.authority}"])),
        raw(session.port, b"GARBAGE\r\n\r\n"),
    ]
    for response in responses:
        head = response.split(b"\r\n\r\n", 1)[0].lower()
        assert b"\r\nserver:" not in head and b"\r\nvia:" not in head
        assert session.token.encode() not in response


@pytest.mark.parametrize(("extra", "expected"), [("Host: attacker.example", 400), ("Authorization: Bearer x", 401)])
def test_duplicate_security_headers_are_rejected(running: LocalServer, extra: str, expected: int) -> None:
    """TEST-LAUNCH-04"""
    session = running.session
    assert session is not None
    assert status_of(raw(session.port, request_bytes(session, [*standard(session), extra]))) == expected


def test_head_requires_authentication(running: LocalServer) -> None:
    """TEST-LAUNCH-04"""
    session = running.session
    assert session is not None
    assert status_of(raw(session.port, request_bytes(session, [f"Host: {session.authority}"], "HEAD"))) == 401


def test_stop_releases_port_credential_threads_and_logs(tmp_path: Path) -> None:
    """TEST-LAUNCH-05"""
    server = LocalServer(tmp_path)
    session = server.start()
    idle = http.client.HTTPConnection("127.0.0.1", session.port, timeout=10)
    idle.request("GET", HEALTH, headers={"Authorization": f"Bearer {session.token}"})
    assert idle.getresponse().read()
    started = time.monotonic()
    assert server.stop() and server.stop()
    idle.close()
    assert time.monotonic() - started < 10
    assert port_is_closed(session.port) and runtime.current() is None
    assert not any(isinstance(h, BoundedFileHandler) for h in logging.getLogger().handlers)
    text = (tmp_path / "logs" / LOG_FILE).read_text(encoding="utf-8")
    events = [json.loads(line)["event"] for line in text.splitlines()]
    assert "server_ready" in events and "server_stopped" in events
    assert session.token not in text


def test_repeated_cycles_use_new_credentials_without_leaking_threads(tmp_path: Path) -> None:
    """TEST-LAUNCH-05"""
    baseline = threading.active_count()
    handles = psutil.Process().num_handles() if sys.platform == "win32" else None
    tokens = set()
    for _ in range(15):
        with LocalServer(tmp_path) as server:
            assert server.session is not None
            tokens.add(server.session.token)
    deadline = time.monotonic() + 10
    while threading.active_count() > baseline and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(tokens) == 15 and threading.active_count() <= baseline
    if handles is not None:
        assert psutil.Process().num_handles() - handles < 100


def test_a_server_cannot_be_started_twice(tmp_path: Path) -> None:
    """TEST-LAUNCH-06"""
    first = LocalServer(tmp_path)
    first.start()
    second = LocalServer(tmp_path)
    with pytest.raises(StartupError, match="already_running"):
        second.start()
    assert second.stop() and runtime.current() is first.session, "a refused instance must not disturb the first"
    assert first.stop()
    with pytest.raises(StartupError, match="already_running"):
        first.start()


def assert_released(tmp_path: Path) -> None:
    assert runtime.current() is None
    assert not any(isinstance(h, BoundedFileHandler) for h in logging.getLogger().handlers)
    with LocalServer(tmp_path / "after") as server:
        assert server.session is not None


def test_readiness_timeout_cleans_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-LAUNCH-06"""
    ports: list[int] = []

    def never_ready(self: LocalServer, session: runtime.Session) -> bool:
        ports.append(session.port)
        return False

    monkeypatch.setattr(LocalServer, "_probe", never_ready)
    with pytest.raises(StartupError, match="not_ready"):
        LocalServer(tmp_path, ready_timeout=0.3).start()
    monkeypatch.undo()
    assert port_is_closed(ports[0])
    assert_released(tmp_path)


@pytest.mark.parametrize(
    ("target", "error", "code"),
    [("bind_loopback_socket", OSError("busy"), "bind_failed"),
     ("create_server", RuntimeError("private detail"), "unexpected")],
)
def test_startup_failures_report_safe_codes_and_clean_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, error: Exception, code: str
) -> None:
    """TEST-LAUNCH-06"""

    def fail(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(launcher, target, fail)
    with pytest.raises(StartupError) as caught:
        LocalServer(tmp_path).start()
    assert caught.value.code == code and "private" not in str(caught.value)
    monkeypatch.undo()
    text = (tmp_path / "logs" / LOG_FILE).read_text(encoding="utf-8")
    assert "startup_failed" in text and "private detail" not in text
    assert_released(tmp_path)


def test_unusable_data_directory_and_debug_are_refused(tmp_path: Path) -> None:
    """TEST-LAUNCH-06"""
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(StartupError, match="data_directory_unavailable"):
        LocalServer(blocker / "inside").start()
    with override_settings(DEBUG=True), pytest.raises(StartupError, match="debug_enabled"):
        LocalServer(tmp_path).start()
    assert_released(tmp_path)


def test_exclusive_socket_is_loopback_and_ephemeral() -> None:
    """TEST-LAUNCH-01"""
    with bind_loopback_socket() as first, bind_loopback_socket() as second:
        assert first.getsockname()[0] == "127.0.0.1"
        assert first.getsockname()[1] != second.getsockname()[1] != 0


def test_command_line_check_forces_product_profile_in_a_unicode_path(tmp_path: Path, fake_ui: Path) -> None:
    """TEST-LAUNCH-07"""
    data = tmp_path / "data folder हिन्दी"
    environment = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.development",
                   "PYTHONPATH": os.pathsep.join([str(ROOT / "apps/backend"), str(ROOT / "apps/desktop")])}
    result = subprocess.run(  # noqa: S603 - fixed argument list
        [sys.executable, "-m", "ioai_launcher", "--check", "--data-dir", str(data), "--ui-dir", str(fake_ui)],
        cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=90, check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["ready"] and report["clean_shutdown"] and report["debug"] is False
    assert "token" not in result.stdout.lower() and "Bearer" not in result.stderr
    assert port_is_closed(report["port"])
    assert (data / "logs" / LOG_FILE).is_file()


def test_window_failures_are_shown_to_the_user_with_a_fixed_code(
    tmp_path: Path, fake_ui: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-LAUNCH-07: the window itself is tested in tests/native."""
    shown: list[str] = []
    monkeypatch.setattr("ioai_launcher.__main__.show_error", shown.append)
    # Mock window dispatch only. File permissions and volume checks use the real OS.
    from types import SimpleNamespace

    monkeypatch.setattr("ioai_launcher.__main__.sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr("core.platform_support.can_open_window", lambda: True)
    monkeypatch.setattr("ioai_launcher.shell.run_desktop", lambda *_: (5, "webview_timeout"))
    assert main(["--data-dir", str(tmp_path / "data"), "--ui-dir", str(fake_ui)]) == 5
    assert shown == ["webview_timeout"]
    monkeypatch.setattr("ioai_launcher.shell.run_desktop", lambda *_: (0, None))
    assert main(["--data-dir", str(tmp_path / "data"), "--ui-dir", str(fake_ui)]) == 0
    assert shown == ["webview_timeout"]


def test_other_platforms_do_not_pretend_to_open_a_window(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """TEST-LAUNCH-07"""
    monkeypatch.setattr("ioai_launcher.__main__.sys.platform", "linux")
    assert main([]) == 2
    error = capsys.readouterr().err
    assert "does not have a desktop window for this platform (linux)" in error and "--check" in error


def test_check_command_exit_codes(tmp_path: Path, fake_ui: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """TEST-LAUNCH-07"""
    ui = ["--ui-dir", str(fake_ui)]
    assert main(["--check", "--data-dir", str(tmp_path / "data"), *ui]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["clean_shutdown"] is True and report["ui_files"] == 2
    assert main(["--check", "--data-dir", str(tmp_path / "data"), "--ui-dir", str(tmp_path / "none")]) == 3
    assert json.loads(capsys.readouterr().out) == {"ready": False, "error": "ui_unavailable"}
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    assert main(["--check", "--data-dir", str(blocker / "inside"), *ui]) == 3
    assert json.loads(capsys.readouterr().out) == {"ready": False, "error": "data_directory_unavailable"}
    assert runtime.current() is None


def test_stop_completes_when_the_wake_up_socket_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-LAUNCH-08: an unusable wake-up socket once left the instance lock held and every later start refused."""
    server = LocalServer(tmp_path)
    server.start()

    def broken(*_: object) -> None:
        raise OSError("not a socket")

    monkeypatch.setattr(server._server.trigger, "pull_trigger", broken)
    assert server.stop()
    assert_released(tmp_path)
