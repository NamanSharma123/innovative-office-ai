"""TEST-EMB-10..: the editor host with the REAL restricted LibreOffice (ADR 0009). Synthetic documents only.

Opt-in (IOAI_INTERACTIVE_TESTS=1): it shows a window for a few seconds. The shell is a plain Win32 window made by
Tk on the test's own thread, which has the same property that matters for the product: if the editor could block
it, this thread would stop answering. The freeze is bounded: only the editor started by this test is suspended,
and a timer resumes it after FREEZE_SECONDS whatever happens.
"""

import ctypes
import os
import sys
import threading
import time
import tkinter
from collections.abc import Iterator
from ctypes import wintypes
from pathlib import Path

import docx
import psutil
import pytest
from editor_probe import processes_under, stop_all

from core.private_dirs import ensure_private_directory
from engine import editor
from engine.detect import detect
from engine.editor import launch_restricted_editor
from engine.embed.host import HostState, Region
from engine.embed.windows import EDITOR_WINDOW_CLASS, Win32Native, WindowsEditorHost
from engine.workcopy import WorkCopies

ENGINE = detect()
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or ENGINE.state != "available" or os.environ.get("IOAI_INTERACTIVE_TESTS") != "1",
    reason="NOT RUN: needs LibreOffice on Windows and IOAI_INTERACTIVE_TESTS=1 (shows a window for a few seconds)",
)
FREEZE_SECONDS = 10
user32 = ctypes.WinDLL("user32")
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND


class Shell:
    def __init__(self) -> None:
        self.root = tkinter.Tk()
        self.root.geometry("1100x760+60+40")
        self.root.update()
        self.handle = int(user32.GetAncestor(wintypes.HWND(self.root.winfo_id()), 2) or 0)  # GA_ROOT

    def pump(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)

    def resize(self, width: int, height: int) -> float:
        began = time.monotonic()
        self.root.geometry(f"{width}x{height}")
        self.root.update()
        return time.monotonic() - began


@pytest.fixture
def shell() -> Iterator[Shell]:
    window = Shell()
    yield window
    window.root.destroy()


class Exposure:
    """How long a window of the editor was visible before it was placed (the stand-alone flash)."""

    def __init__(self, pid_of: object) -> None:
        self.first_visible: float | None = None
        self.stop = threading.Event()
        self.native = Win32Native()
        self.pid_of = pid_of
        self.thread = threading.Thread(target=self._watch, daemon=True)
        self.thread.start()

    def _watch(self) -> None:
        while not self.stop.is_set():
            pid = self.pid_of() if callable(self.pid_of) else None
            if pid is not None:
                for handle in self.native.editor_windows(pid):
                    if self.native.class_name(handle) == EDITOR_WINDOW_CLASS and user32.IsWindowVisible(handle):
                        self.first_visible = self.first_visible or time.monotonic()
            time.sleep(0.002)


def test_embedded_editor_follows_the_shell_and_survives_a_bounded_freeze(tmp_path: Path, shell: Shell) -> None:
    """TEST-EMB-10: cold start inside the shell, resize, bounded freeze of the editor, recovery."""
    source = ensure_private_directory(tmp_path / "user") / "original.docx"
    docx.Document().save(str(source))
    original = source.read_bytes()
    copies = WorkCopies(ensure_private_directory(tmp_path / "copies"))
    session = copies.open(source)
    profiles = ensure_private_directory(tmp_path / "profiles")
    visible_editor = None
    host: WindowsEditorHost | None = None
    try:
        began = time.monotonic()
        launch_restricted_editor(ENGINE, profiles, copies.copy_path(session), hidden=True)
        visible_editor, _ = editor._restricted[-1]

        def pid() -> int | None:
            return visible_editor.pid if visible_editor.poll() is None else None

        exposure = Exposure(pid)
        host = WindowsEditorHost(lambda: shell.handle, pid)
        host.set_region(Region(200, 80, 700, 560, 1100))
        host.start()
        while host.status().state is not HostState.READY and time.monotonic() - began < 90:
            shell.pump(0.05)
        assert host.status().state is HostState.READY, host.status()
        ready_after = time.monotonic() - began
        shell.pump(0.5)
        exposure.stop.set()
        placed = Win32Native()
        assert host.adopted is not None and user32.IsWindowVisible(host.adopted)
        rectangle = wintypes.RECT()
        user32.GetWindowRect(wintypes.HWND(host.adopted), ctypes.byref(rectangle))
        assert (rectangle.right - rectangle.left, rectangle.bottom - rectangle.top) != (0, 0)
        assert placed.class_name(host.adopted) == EDITOR_WINDOW_CLASS
        print(f"\ncold start to embedded editor: {ready_after:.2f} s; visible before placement: "
              f"{'never seen' if exposure.first_visible is None else 'seen'}")

        healthy = shell.resize(900, 700)
        shell.pump(0.4)
        assert healthy < 0.5

        resumed = threading.Event()
        processes = [psutil.Process(p.pid) for p in processes_under(editor._restricted[-1][1])]
        assert processes, "no editor process to freeze"

        def resume() -> None:
            for process in processes:
                try:
                    process.resume()
                except psutil.Error:
                    pass
            resumed.set()

        timer = threading.Timer(FREEZE_SECONDS, resume)
        timer.daemon = True
        timer.start()
        try:
            for process in processes:
                process.suspend()
            frozen_resizes = []
            states = set()
            end = time.monotonic() + 5
            while time.monotonic() < end:
                frozen_resizes.append(shell.resize(950 + int(time.monotonic() * 10) % 40, 700))
                states.add(host.status().state)
                shell.pump(0.1)
            print(f"worst application-window resize while the editor is frozen: {max(frozen_resizes) * 1000:.0f} ms")
            assert max(frozen_resizes) < 0.5, "the editor blocked the application window"
            assert HostState.UNRESPONSIVE in states
        finally:
            timer.cancel()
            resume()
        assert resumed.is_set()
        end = time.monotonic() + 20
        while host.status().state is not HostState.READY and time.monotonic() < end:
            shell.pump(0.05)
        assert host.status().state is HostState.READY, host.status()
    finally:
        if host is not None:
            host.stop()
        try:
            stop_all(profiles)
        finally:
            editor._restricted.clear()
    assert source.read_bytes() == original
