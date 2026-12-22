"""The real Windows desktop application (SR-06, SR-24). Opens a window briefly. Skips are NOT RUN."""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psutil
import pytest

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "apps/frontend/dist"
HARNESS = ROOT / "tests/native/desktop_harness.py"

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")


def port_is_closed(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) != 0


def processes_using(path: Path) -> list[int]:
    found = []
    for process in psutil.process_iter(["pid", "cmdline"]):
        if str(path).lower() in " ".join(process.info["cmdline"] or []).lower():
            found.append(process.info["pid"])
    return found


def stop_test_editors(data: Path) -> None:
    """Safety net: an editor opened with this run's temporary profile never survives the test."""
    needle = (data / "editor-profiles").as_uri().lower() + "/"
    for process in psutil.process_iter(["cmdline"]):
        if needle in " ".join(process.info["cmdline"] or []).lower():
            try:
                process.kill()
            except psutil.Error:
                continue


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    if not (DIST / "index.html").is_file():
        pytest.skip("NOT RUN: build the frontend first")
    work = tmp_path_factory.mktemp("desktop")
    data = work / "data folder हिन्दी"
    out = Path(os.environ.get("IOAI_NATIVE_REPORT_DIR") or work / "out")
    out.mkdir(parents=True, exist_ok=True)
    report_path = work / "report.json"
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(ROOT / "apps/backend"), str(ROOT / "apps/desktop")]),
        # Hostile inherited variables that must be ignored.
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--remote-debugging-port=9339",
        "WEBVIEW2_USER_DATA_FOLDER": str(work / "attacker-profile"),
        "PYWEBVIEW_LOG": "DEBUG",
    }
    environment.pop("IOAI_HARNESS_QUICK", None)
    result = subprocess.run(  # noqa: S603 - fixed argument list
        [sys.executable, str(HARNESS), str(data), str(DIST), str(out), str(report_path)],
        env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=150, check=False,
    )
    stop_test_editors(data)
    assert report_path.is_file(), result.stderr[-3000:]
    report: dict[str, Any] = json.loads(report_path.read_text(encoding="utf-8"))
    token = report.pop("token_for_leak_check", None)
    report_path.unlink()
    log = (data / "logs/app.log").read_text(encoding="utf-8")
    if token:
        report["token_in_output"] = token in result.stdout + result.stderr + log
        leaked = []
        for path in data.rglob("*"):
            if path.is_file() and token.encode() in path.read_bytes():
                leaked.append(path.name)
        report["files_containing_token"] = leaked
    report["log"] = log
    deadline = time.monotonic() + 10
    while processes_using(data) and time.monotonic() < deadline:
        time.sleep(0.2)
    report["leftover_processes"] = processes_using(data)
    report["leftover_profiles"] = [p.name for p in (data / "webview").glob("profile-*")]
    report["attacker_profile_used"] = (work / "attacker-profile").exists()
    report["stderr_tail"] = result.stderr[-3000:]
    (out / "desktop-report.json").write_text(json.dumps({**report, "log": None}, indent=1), encoding="utf-8")
    assert "error" not in report, (report["error"], report.get("blocked"), report["stderr_tail"], log[-3000:])
    return report


def test_dashboard_is_authenticated_by_the_native_layer(run: dict[str, Any]) -> None:
    """TEST-NAT-01"""
    assert run["exit_code"] == 0 and run["failure"] is None
    assert run["credentials_attached"] >= 3
    assert run["reload_ready"] and run["diagnostics_shown"]
    assert run["probe"]["api"] == 200


def test_the_token_never_reaches_the_page_logs_or_disk(run: dict[str, Any]) -> None:
    """TEST-NAT-03"""
    assert run["exposure"] == {
        "dom": False, "url": False, "cookie": "", "local": 0, "session": 0, "nativeFunctions": 0, "resources": False,
    }
    assert run["token_in_output"] is False
    assert run["files_containing_token"] == []


def test_developer_tools_messages_and_host_objects_are_off(run: dict[str, Any]) -> None:
    """TEST-NAT-01"""
    assert run["settings"] and not any(run["settings"].values())
    assert run["webview_command_lines"]
    for line in run["webview_command_lines"]:
        assert "remote-debugging-port" not in line
    assert any("--host-resolver-rules" in line for line in run["webview_command_lines"])
    assert not run["attacker_profile_used"]


@pytest.mark.parametrize(
    "name",
    ["remote_navigation", "api_navigation", "other_port", "file_navigation", "new_window", "new_window_same_origin",
     "external_scheme", "bridge_message"],
)
def test_the_window_cannot_leave_the_application(run: dict[str, Any], name: str) -> None:
    """TEST-NAT-01"""
    attempt = run["attempts"][name]
    assert attempt["stayed"] and attempt["app_present"]


def test_blocks_are_observed_by_the_native_guards(run: dict[str, Any]) -> None:
    """TEST-NAT-01: guards fired rather than the attempts merely failing by themselves."""
    assert run["blocked"].get("navigation", 0) >= 3
    assert run["blocked"].get("new_window", 0) >= 1
    assert run["blocked"].get("web_message", 0) == 0
    assert run["probe"]["remote"] == "blocked" and run["probe"]["otherLoopback"] == "blocked"


def test_the_real_file_dialog_grants_an_id_without_revealing_the_path(run: dict[str, Any]) -> None:
    """TEST-NAT-07"""
    dialog = run["file_dialog"]
    assert dialog["cancel"] == {"status": 200, "body": {"selected": False, "document": None}}
    chosen = dialog["choose"]
    assert chosen["status"] == 200 and chosen["body"]["selected"] is True
    assert chosen["body"]["document"]["name"] == "रिपोर्ट २०२६.docx"
    assert dialog["folder_name_in_reply"] is False
    assert "चुनी" not in run["log"] and "docx" not in run["log"]


def test_a_new_document_from_home_opens_inside_the_window_without_a_save_dialog(run: dict[str, Any]) -> None:
    """TEST-ENG-08 (ADDENDUM-002): the tile starts an untitled document in the application's own window."""
    from engine.detect import detect

    if detect().state != "available":
        pytest.skip("NOT RUN: supported LibreOffice not installed")
    flow = run["create_flow"]
    assert flow["hash"] == "#/writer"
    assert flow["dialog_seen"] is False  # no Save As before editing begins
    assert flow["editor_ready_ms"] is not None, "the in-window editor never reported ready"
    assert flow["old_message_shown"] is False  # "LibreOffice is opening it in a separate window" is gone
    assert flow["files_created"] == []  # nothing is written until the person saves
    assert "docx" not in run["log"]


def test_closing_the_window_cleans_up(run: dict[str, Any]) -> None:
    """TEST-NAT-04"""
    assert port_is_closed(run["port"])
    assert run["leftover_processes"] == []
    assert run["leftover_profiles"] == []
    assert '"event":"server_stopped"' in run["log"]


def environment_for_child() -> dict[str, str]:
    paths = os.pathsep.join([str(ROOT / "apps/backend"), str(ROOT / "apps/desktop")])
    environment = {**os.environ, "PYTHONPATH": paths}
    environment.pop("IOAI_HARNESS_QUICK", None)
    return environment


def test_a_window_without_guards_is_closed_not_used(tmp_path: Path) -> None:
    """TEST-NAT-08: fail closed, using a simulated installation failure."""
    if not (DIST / "index.html").is_file():
        pytest.skip("NOT RUN: build the frontend first")
    report_path = tmp_path / "report.json"
    data = tmp_path / "data"
    started = time.monotonic()
    result = subprocess.run(  # noqa: S603 - fixed argument list
        [sys.executable, str(HARNESS), str(data), str(DIST), str(tmp_path / "out"), str(report_path)],
        env={**environment_for_child(), "IOAI_HARNESS_BREAK_GUARDS": "1"}, capture_output=True, timeout=90,
        check=False,
    )
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert result.returncode == 5 and report["failure"] == "webview_guard_failed"
    # Closed on the failure itself, not by the 30 second timeout.
    assert time.monotonic() - started < 25
    log = (data / "logs/app.log").read_text(encoding="utf-8")
    assert "window.page_loaded" not in log and '"event":"server_stopped"' in log
    assert processes_using(data) == []


def main_windows(process_id: int) -> list[int]:
    """Visible top-level windows with the product title that belong to a process."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle: int, _: int) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        title = ctypes.create_unicode_buffer(128)
        user32.GetWindowTextW(wintypes.HWND(handle), title, 128)
        visible = user32.IsWindowVisible(wintypes.HWND(handle))
        if owner.value == process_id and visible and title.value == "Innovative Office AI":
            found.append(handle)
        return True

    user32.EnumWindows(visit, 0)
    return found


def test_the_product_entry_point_opens_a_window_and_exits_cleanly(tmp_path: Path) -> None:
    """TEST-NAT-10: `python -m ioai_launcher` with no harness, closed the way a user closes it."""
    if not (DIST / "index.html").is_file():
        pytest.skip("NOT RUN: build the frontend first")
    import ctypes

    data = tmp_path / "data"
    log_path = data / "logs/app.log"
    process = subprocess.Popen(  # noqa: S603 - fixed argument list
        [sys.executable, "-m", "ioai_launcher", "--data-dir", str(data)],
        cwd=tmp_path, env=environment_for_child(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        # A venv launcher runs the interpreter as a child, so the window may belong to either.
        def window() -> list[int]:
            ids = [process.pid] + [child.pid for child in psutil.Process(process.pid).children(recursive=True)]
            return [handle for pid in ids for handle in main_windows(pid)]

        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
            if "window.page_loaded" in text and window():
                break
            assert process.poll() is None, process.communicate()
            time.sleep(0.2)
        handles = window()
        assert handles
        time.sleep(1.5)
        ctypes.windll.user32.PostMessageW(handles[0], 0x0010, 0, 0)  # WM_CLOSE
        output, errors = process.communicate(timeout=40)
    finally:
        if process.poll() is None:
            for child in psutil.Process(process.pid).children(recursive=True):
                child.kill()
            process.kill()
    log = log_path.read_text(encoding="utf-8")
    assert process.returncode == 0, errors[-2000:]
    assert '"event":"server_stopped"' in log
    # The health call succeeded: no refusal was logged.
    assert "request_rejected" not in log and "credential_hook_failed" not in log
    assert b"Bearer" not in output + errors
    deadline = time.monotonic() + 10
    while processes_using(data) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert processes_using(data) == []
    assert list((data / "webview").glob("profile-*")) == []

