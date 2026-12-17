"""TEST-EMB-20..: a new untitled document inside the application window (ADR 0009), real LibreOffice.

Opt-in (IOAI_INTERACTIVE_TESTS=1): it shows a window and takes the keyboard for a few seconds. Synthetic content only.
What is checked is what the editor saved in its private working folder, read back with an independent library.
"""

import os
import secrets
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import docx
import psutil
import pytest
from editor_probe import stop_all
from embed_support import Exposure, Shell
from ui_input import focus, press, type_text

from core.private_dirs import ensure_private_directory
from engine import editor, editor_agent
from engine.detect import detect
from engine.embed import agent as agent_module
from engine.embed.agent import AgentError
from engine.embed.host import HostState, Region
from engine.embed.session import EmbeddedSession, SessionError, Timings
from engine.embed.windows import WindowsEditorHost

ENGINE = detect()
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or ENGINE.state != "available" or os.environ.get("IOAI_INTERACTIVE_TESTS") != "1",
    reason="NOT RUN: needs LibreOffice on Windows and IOAI_INTERACTIVE_TESTS=1 (shows a window, takes the keyboard)",
)
REGION = Region(180, 70, 760, 560, 1100)


@pytest.fixture
def shell() -> Iterator[Shell]:
    window = Shell()
    yield window
    window.root.destroy()


def make_session(tmp_path: Path, shell: Shell) -> EmbeddedSession:
    profiles = ensure_private_directory(tmp_path / "profiles")
    return EmbeddedSession(
        ENGINE, profiles, tmp_path / "untitled", lambda: shell.handle,
        lambda pid: WindowsEditorHost(lambda: shell.handle, pid),
    )


def open_while_pumping(session: EmbeddedSession, shell: Shell, kind: str) -> tuple[Timings, float, float | None]:
    """open_untitled runs on a worker thread while this thread keeps the shell window alive, as the product does."""
    result: dict[str, object] = {}
    exposure = Exposure(session._editor_pid)  # noqa: SLF001 - the test needs the process id the host follows

    def run() -> None:
        try:
            result["timings"] = session.open_untitled(kind, REGION)
        except SessionError as error:
            result["error"] = error.code

    began = time.monotonic()
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    while worker.is_alive() and time.monotonic() - began < 120:
        shell.pump(0.02)
    elapsed = time.monotonic() - began
    exposure.stop.set()
    assert "error" not in result, result.get("error")
    timings = result["timings"]
    assert isinstance(timings, Timings)
    return timings, elapsed, exposure.first_visible


def end(session: EmbeddedSession) -> None:
    session.close()
    stop_all(session.profiles_root)
    editor._restricted.clear()


def editor_of(session: EmbeddedSession) -> tuple[int, set[int]]:
    host = session.host
    assert isinstance(host, WindowsEditorHost) and host.adopted is not None
    pid = session._editor_pid()  # noqa: SLF001
    assert pid is not None
    return host.adopted, {pid}


def test_new_untitled_writer_opens_inside_the_window_and_is_saved_only_on_request(tmp_path: Path, shell: Shell) -> None:
    """TEST-EMB-20: no file before Save, no stand-alone window, typing, a copy for Save, PDF, clean end."""
    session = make_session(tmp_path, shell)
    try:
        timings, elapsed, first_visible = open_while_pumping(session, shell, "writer")
        assert session.shown_at is not None
        print(f"\ncold new Writer document, click to editable: {elapsed:.2f} s; steps (ms): {timings}")
        assert first_visible is not None and first_visible >= session.shown_at - 0.02
        assert session.status().state is HostState.READY
        assert list(session.working.iterdir()) == []
        agent = session.agent
        assert agent is not None
        assert agent.call("state") == {"kind": "writer", "modified": False}

        adopted, pids = editor_of(session)
        assert focus(adopted, pids), "the editor could not be given the focus (NOT RUN, nothing was typed)"
        type_text("Typed inside the application window", pids)
        press("enter", pids=pids)
        type_text("नमस्ते दुनिया", pids)
        shell.pump(0.5)
        assert agent.call("state")["modified"] is True

        agent.call("dispatch", {"name": "bold", "arguments": {}})
        assert agent.call("store_copy", {"name": "My document"}) > 0
        saved = session.working / "My document.docx"
        assert [p.text for p in docx.Document(str(saved)).paragraphs] == [
            "Typed inside the application window", "नमस्ते दुनिया",
        ]
        # A copy in the private folder is not a Save: the document is still unsaved until the application says so.
        assert agent.call("state")["modified"] is True
        assert agent.call("mark_saved") is True
        assert agent.call("state")["modified"] is False
        assert agent.call("export_pdf", {"name": "My document"}) > 0
        assert (session.working / "My document.pdf").read_bytes().startswith(b"%PDF")
    finally:
        pid = session._editor_pid()  # noqa: SLF001
        end(session)
    assert pid is None or not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    assert not session.folder.exists()


def test_the_agent_refuses_everything_outside_its_list(tmp_path: Path, shell: Shell) -> None:
    """TEST-EMB-21: names that are paths, unknown commands, bad arguments, a second document."""
    session = make_session(tmp_path, shell)
    try:
        open_while_pumping(session, shell, "sheets")
        agent = session.agent
        assert agent is not None
        refused = [
            ("store_copy", {"name": "..\\escape"}), ("store_copy", {"name": "a/b"}), ("store_copy", {"name": "C:\\x"}),
            ("store_copy", {"name": ".hidden"}), ("store_copy", {"name": "x" * 200}), ("store_copy", {"name": None}),
            ("export_pdf", {"name": "..\\..\\x"}), ("dispatch", {"name": ".uno:Quit", "arguments": {}}),
            ("dispatch", {"name": "bold", "arguments": {"extra": 1}}),
            ("dispatch", {"name": "font_size", "arguments": {"value": 100000}}),
            ("dispatch", {"name": "insert_table", "arguments": {"columns": 0, "rows": 2}}),
            ("open_url", {}), ("store", {}), ("new", {"kind": "sheets"}), ("new", {"kind": "../../x"}),
        ]
        for command, params in refused:
            with pytest.raises(AgentError):
                agent.call(command, params)
        assert not any(session.folder.parent.glob("**/escape*"))
        assert agent.call("state")["kind"] == "sheets"
    finally:
        end(session)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (".uno:Save", "save"), (".uno:SaveAs", "save_as"), (".uno:SaveACopy", "save_as"),
        (".uno:ExportToPDF", "export_pdf"), (".uno:CloseDoc", "close"), (".uno:Quit", "close"),
        (".uno:Open", "blocked"), (".uno:NewDoc", "blocked"), ("private:factory/scalc", "blocked"),
        ("file:///C:/x.docx", "blocked"), ("vnd.sun.star.script:a.b", "blocked"), ("macro:///a", "blocked"),
        (".uno:Save?AsTemplate:bool=true", "save"), (".uno:Bold", None), (".uno:Undo", None),
    ],
)
def test_file_commands_of_the_editor_are_classified(url: str, expected: str | None) -> None:
    """TEST-EMB-23: which commands become product requests, which are refused, which run."""
    assert editor_agent.route(url) == expected


def wait_request(session: EmbeddedSession, shell: Shell) -> str | None:
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        shell.pump(0.1)
        agent = session.agent
        assert agent is not None
        request = agent.take_request()
        if request is not None:
            return request
    return None


def test_save_shortcuts_inside_the_editor_become_requests_to_the_application(tmp_path: Path, shell: Shell) -> None:
    """TEST-EMB-24 (B20): real Ctrl+S and Ctrl+Shift+S. No LibreOffice dialog appears and nothing is written."""
    session = make_session(tmp_path, shell)
    try:
        open_while_pumping(session, shell, "writer")
        adopted, pids = editor_of(session)
        assert focus(adopted, pids), "the editor could not be given the focus (NOT RUN, nothing was typed)"
        type_text("unsaved words", pids)
        shell.pump(0.5)
        before = visible_windows(pids)
        press("ctrl", "s", pids=pids)
        assert wait_request(session, shell) == "save"
        press("ctrl", "shift", "s", pids=pids)
        assert wait_request(session, shell) == "save_as"
        assert visible_windows(pids) == before, "a Save shortcut opened a LibreOffice dialog"
        for key in ("o", "n"):
            press("ctrl", key, pids=pids)
            shell.pump(2.0)
            assert visible_windows(pids) == before, f"Ctrl+{key.upper()} opened a LibreOffice dialog or window"
        assert list(session.working.glob("*.docx")) == []
        agent = session.agent
        assert agent is not None and agent.call("state")["modified"] is True
    finally:
        end(session)


def visible_windows(pids: set[int]) -> list[str]:
    """Visible top-level document and dialog windows of the editor (tooltips and helper windows are not counted)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    found: list[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(handle: int, _: int) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        if owner.value in pids and user32.IsWindowVisible(wintypes.HWND(handle)):
            name = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(wintypes.HWND(handle), name, 64)
            if name.value in ("SALFRAME", "SALSUBFRAME", "#32770"):
                title = ctypes.create_unicode_buffer(128)
                user32.GetWindowTextW(wintypes.HWND(handle), title, 128)
                found.append(f"{name.value}:{title.value}")
        return True

    user32.EnumWindows(each, 0)
    return sorted(found)


def attack(session_profile: Path, tmp_path: Path, seconds: float = 6.0) -> bool:
    """What a hostile program of the same user does: asks the running editor, through LibreOffice's instance pipe, to
    open a UNO endpoint. Returns whether an endpoint appeared. The attacking process is ended with its job."""
    from ioai_launcher.process_group import ProcessGroup

    marker = "ioai-attack-" + secrets.token_hex(6)
    assert ENGINE.program is not None
    with ProcessGroup(memory_limit_bytes=1024 * 1024 * 1024, process_limit=4) as group:
        process = group.spawn([
            str(ENGINE.program / "soffice.bin"), f"-env:UserInstallation={session_profile.as_uri()}", "--headless",
            "--invisible", "--norestore", "--nologo", "--nodefault", f"--accept=pipe,name={marker};urp;",
        ], stdin=-3, stdout=-3, stderr=-3, cwd=str(tmp_path), env=editor.editor_environment())
        deadline = time.monotonic() + seconds
        found = False
        while time.monotonic() < deadline and not found:
            found = any(marker in name for name in os.listdir("\\\\.\\pipe\\"))  # noqa: PTH208 - the pipe namespace
            time.sleep(0.2)
        process.kill()
    return found


def profile_of(session: EmbeddedSession) -> Path:
    found = [p for p in session.profiles_root.iterdir() if p.name.startswith("editor-")]
    assert len(found) == 1
    return found[0]


def test_a_program_of_the_same_user_cannot_open_a_door_into_a_running_editor(tmp_path: Path, shell: Shell) -> None:
    """TEST-EMB-22 (B19): no UNO endpoint in the command line, and the instance pipe refuses the same user, both
    before a document exists and while one is open."""
    session = make_session(tmp_path, shell)
    try:
        session.prepare()
        pid = session._editor_pid()  # noqa: SLF001
        assert pid is not None
        assert not any(a.startswith("--accept") for a in psutil.Process(pid).cmdline())
        assert agent_module.listening_endpoints(pid) == 0
        assert attack(profile_of(session), tmp_path) is False, "a UNO endpoint was opened before the document existed"
        open_while_pumping(session, shell, "writer")
        assert attack(profile_of(session), tmp_path) is False, "a UNO endpoint was opened into an open document"
        agent = session.agent
        assert agent is not None and agent.call("state")["kind"] == "writer"
    finally:
        end(session)


def test_the_attack_used_above_works_when_the_lock_is_taken_away(
    tmp_path: Path, shell: Shell, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST-EMB-25: control for TEST-EMB-22. Without the lock the same attack succeeds, so a pass there counts."""

    def no_lock(self: agent_module.InstancePipeLock) -> None:
        while not self._stop.is_set():  # noqa: SLF001
            self.locked.set()
            time.sleep(0.01)

    monkeypatch.setattr(agent_module.InstancePipeLock, "_run", no_lock)
    session = make_session(tmp_path, shell)
    try:
        open_while_pumping(session, shell, "writer")
        assert attack(profile_of(session), tmp_path, seconds=15.0) is True
    finally:
        end(session)


def test_the_editor_ends_and_keeps_unsaved_work_when_the_application_is_gone(tmp_path: Path, shell: Shell) -> None:
    """TEST-EMB-26: the channel closes (as when the application dies). No orphan editor; a recovery copy exists."""
    session = make_session(tmp_path, shell)
    try:
        open_while_pumping(session, shell, "writer")
        adopted, pids = editor_of(session)
        assert focus(adopted, pids), "the editor could not be given the focus (NOT RUN, nothing was typed)"
        type_text("Work that must survive", pids)
        shell.pump(0.8)
        agent = session.agent
        assert agent is not None and agent.call("state")["modified"] is True
        pid = next(iter(pids))
        with agent._lock:  # noqa: SLF001 - simulate the application's end of the channel disappearing
            writer, agent._writer = agent._writer, None  # noqa: SLF001
        assert writer is not None
        os.close(writer)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline and psutil.pid_exists(pid):
            shell.pump(0.2)
        assert not psutil.pid_exists(pid), "an orphan editor was left running"
        recovered = docx.Document(str(session.working / "recovery.docx"))
        assert [p.text for p in recovered.paragraphs] == ["Work that must survive"]
    finally:
        end(session)


@pytest.mark.parametrize(("kind", "suffix"), [("sheets", ".xlsx"), ("slides", ".pptx")])
def test_sheets_and_slides_open_inside_the_window(tmp_path: Path, shell: Shell, kind: str, suffix: str) -> None:
    """TEST-EMB-27: the same host, agent and isolation for the other two editors."""
    session = make_session(tmp_path, shell)
    seen: list[object] = []
    stop = threading.Event()

    def watch() -> None:
        while not stop.wait(0.5):
            pid = session._editor_pid()  # noqa: SLF001
            host = session.host
            if pid is not None and isinstance(host, WindowsEditorHost) and host.adopted:
                seen[:] = [visible_windows({pid}), WindowsEditorHost.status(host), host.adopted]

    threading.Thread(target=watch, daemon=True).start()
    try:
        try:
            open_while_pumping(session, shell, kind)
        except AssertionError as failure:
            raise AssertionError(f"{failure} windows={seen}") from None
        finally:
            stop.set()
        assert session.status().state is HostState.READY
        agent = session.agent
        assert agent is not None
        assert agent.call("store_copy", {"name": "check"}, timeout=60) > 0
        assert (session.working / ("check" + suffix)).is_file()
    finally:
        end(session)
