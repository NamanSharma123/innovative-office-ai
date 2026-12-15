"""TEST-EMB-20..: a new untitled document inside the application window (ADR 0009), real LibreOffice.

Opt-in (IOAI_INTERACTIVE_TESTS=1): it shows a window and takes the keyboard for a few seconds. Synthetic content only.
What is checked is what the editor saved in its private working folder, read back with an independent library.
"""

import os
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
from engine import editor
from engine.detect import detect
from engine.embed.broker import BrokerError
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


def test_new_untitled_writer_opens_inside_the_window_and_saves_on_request(tmp_path: Path, shell: Shell) -> None:
    """TEST-EMB-20: no save dialog, no file before Save, no stand-alone window, typing, Save, PDF, clean end."""
    session = make_session(tmp_path, shell)
    try:
        timings, elapsed, first_visible = open_while_pumping(session, shell, "writer")
        assert session.shown_at is not None
        print(f"\ncold new Writer document, click to editable: {elapsed:.2f} s; steps (ms): {timings}")
        # Never visible before the host had placed it and the broker revealed it: no stand-alone editor window.
        assert first_visible is not None and first_visible >= session.shown_at - 0.02
        assert session.status().state is HostState.READY
        # Nothing was created for the person: the private working folder is empty until the first Save.
        assert list(session.working.iterdir()) == []
        assert session.broker is not None
        assert session.broker.call("state") == {"kind": "writer", "modified": False, "saved_once": False}

        host = session.host
        assert isinstance(host, WindowsEditorHost) and host.adopted is not None
        pids = {psutil.Process(session._editor_pid()).pid}  # noqa: SLF001
        assert focus(host.adopted, pids), "the editor could not be given the focus (NOT RUN, nothing was typed)"
        type_text("Typed inside the application window", pids)
        press("enter", pids=pids)
        type_text("नमस्ते दुनिया", pids)
        shell.pump(0.5)
        state = session.broker.call("state")
        assert state["modified"] is True and state["saved_once"] is False

        session.broker.call("dispatch", {"name": "bold", "arguments": {}})  # a toolbar command, by allowlisted name
        size = session.broker.call("store_as", {"name": "My document"})
        assert size > 0
        saved = session.working / "My document.docx"
        assert [p.text for p in docx.Document(str(saved)).paragraphs] == [
            "Typed inside the application window", "नमस्ते दुनिया",
        ]
        assert session.broker.call("state")["saved_once"] is True
        assert session.broker.call("export_pdf", {"name": "My document"}) > 0
        assert (session.working / "My document.pdf").read_bytes().startswith(b"%PDF")
    finally:
        pid = session._editor_pid()  # noqa: SLF001
        session.close()
        stop_all(session.profiles_root)
        editor._restricted.clear()
    assert pid is None or not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    assert not session.folder.exists()


def test_the_broker_refuses_everything_outside_its_list(tmp_path: Path, shell: Shell) -> None:
    """TEST-EMB-21: names that are paths, unknown commands, bad arguments, a second document."""
    session = make_session(tmp_path, shell)
    try:
        open_while_pumping(session, shell, "sheets")
        broker = session.broker
        assert broker is not None
        refused = [
            ("store_as", {"name": "..\\escape"}), ("store_as", {"name": "a/b"}), ("store_as", {"name": "C:\\x"}),
            ("store_as", {"name": ".hidden"}), ("store_as", {"name": "x" * 200}), ("store_as", {"name": None}),
            ("export_pdf", {"name": "..\\..\\x"}), ("dispatch", {"name": ".uno:Quit", "arguments": {}}),
            ("dispatch", {"name": "bold", "arguments": {"extra": 1}}),
            ("dispatch", {"name": "font_size", "arguments": {"value": 100000}}),
            ("dispatch", {"name": "insert_table", "arguments": {"columns": 0, "rows": 2}}),
            ("open_url", {}), ("new", {"kind": "sheets"}), ("new", {"kind": "../../x"}),
        ]
        for command, params in refused:
            with pytest.raises(BrokerError):
                broker.call(command, params)
        assert not any(session.folder.parent.glob("**/escape*"))
        assert broker.call("state")["kind"] == "sheets"  # still alive and unchanged after all of that
    finally:
        session.close()
        stop_all(session.profiles_root)
        editor._restricted.clear()


STRANGER = """
import sys, time, uno
local = uno.getComponentContext()
resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
try:
    context = resolver.resolve("uno:pipe,name=" + sys.argv[1] + ";urp;StarOffice.ComponentContext")
    desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
    print("CONNECTED", desktop.getComponents().hasMoreElements(), flush=True)
except Exception:
    print("REFUSED", flush=True)
"""
STRANGER_SECONDS = 20


def stranger_result(session: EmbeddedSession, tmp_path: Path) -> tuple[str, str]:
    """What a program of the same user can do, finding the pipe name the way malware would: from the process list.

    Runs in a job that ends with it: LibreOffice's Python starts a child that would otherwise outlive a timeout."""
    from ioai_launcher.process_group import ProcessGroup
    from jobs.process_runner import clean_environment

    pid = session._editor_pid()  # noqa: SLF001
    assert pid is not None
    arguments = psutil.Process(pid).cmdline()
    pipes = [a.split("name=", 1)[1].split(";", 1)[0] for a in arguments if a.startswith("--accept=pipe,name=")]
    assert pipes, "the pipe name is not in the editor's command line"
    script = tmp_path / "stranger.py"
    script.write_text(STRANGER, encoding="utf-8")
    import subprocess

    with ProcessGroup(memory_limit_bytes=256 * 1024 * 1024, process_limit=2) as group:
        process = group.spawn(
            [str(ENGINE.python), "-s", "-P", "-B", str(script), pipes[0]], stdin=-3, stdout=-1, stderr=-3,
            cwd=str(tmp_path), env=clean_environment(tmp_path),
        )
        try:
            output, _ = process.communicate(timeout=STRANGER_SECONDS)
        except subprocess.TimeoutExpired:
            return "NO_ANSWER", pipes[0]
        finally:
            process.kill()
    return output.decode(errors="replace").strip().split(" ")[0] or "NO_ANSWER", pipes[0]


def test_a_stranger_of_the_same_user_cannot_use_the_editor_pipe_while_the_broker_holds_it(
    tmp_path: Path, shell: Shell,
) -> None:
    """TEST-EMB-22: negative test for the UNO channel. The residual risk is written in the threat model addendum:
    the name is readable from the process list, and the pipe is open to a same-user program before the broker has
    attached and after the broker has ended."""
    session = make_session(tmp_path, shell)
    try:
        open_while_pumping(session, shell, "writer")
        result, name = stranger_result(session, tmp_path)
        print(f"\nstranger result while the broker is attached: {result}")
        assert result in ("NO_ANSWER", "REFUSED"), "a stranger controlled the editor"
        assert session.broker is not None
        assert session.broker.call("state")["kind"] == "writer"  # the broker was not disturbed
        assert name not in " ".join(psutil.Process(session.broker._process.pid).cmdline())  # noqa: SLF001
    finally:
        session.close()
        stop_all(session.profiles_root)
        editor._restricted.clear()
