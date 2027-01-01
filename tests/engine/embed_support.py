"""Shared by the embedded-editor tests: a plain Win32 shell window (Tk, on the test's own thread) and a watcher that
records when a window of the editor first becomes visible."""

import ctypes
import sys
import threading
import time
import tkinter
from collections.abc import Callable
from ctypes import wintypes

import pytest

from engine.embed.windows import EDITOR_WINDOW_CLASS, Win32Native

if sys.platform != "win32":
    pytest.skip("NOT RUN: drives real windows of the Windows editor", allow_module_level=True)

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


class Exposure:
    """How long a window of the editor was visible before it was placed (the stand-alone flash)."""

    def __init__(self, pid_of: Callable[[], int | None]) -> None:
        self.first_visible: float | None = None
        self.stop = threading.Event()
        self.native = Win32Native()
        self.pid_of = pid_of
        self.thread = threading.Thread(target=self._watch, daemon=True)
        self.thread.start()

    def _watch(self) -> None:
        while not self.stop.is_set():
            pid = self.pid_of()
            if pid is not None:
                for handle in self.native.editor_windows(pid):
                    if self.native.class_name(handle) == EDITOR_WINDOW_CLASS and user32.IsWindowVisible(handle):
                        self.first_visible = self.first_visible or time.monotonic()
            time.sleep(0.002)
