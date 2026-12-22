"""Windows implementation of the editor host (ADR 0009).

The editor window becomes a borderless tool window that lies directly above the application window. It is not a child
and has no owner: both relations make Windows wait for the editor whenever the application window is resized, which
froze the application for as long as the editor was frozen (spike, 2026-12-15). Placement uses
`SWP_ASYNCWINDOWPOS`, so the call returns at once even when the editor does not answer.

One daemon thread does every native call that touches the editor. The status is a plain value under a lock, so
asking for it never waits on the thread.
"""

from __future__ import annotations

import contextlib
import ctypes
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any, Protocol

from engine.embed.host import EditorHost, HostState, HostStatus, Region

EDITOR_WINDOW_CLASS = "SALFRAME"
POLL_SECONDS = 0.05
PROBE_MILLISECONDS = 250
UNRESPONSIVE_AFTER_SECONDS = 2.0
ATTACH_TIMEOUT_SECONDS = 90.0
WORKER_STALL_SECONDS = 3.0
REPOST_SECONDS = 0.25  # at most this often is a move posted to an editor that has not yet applied the last one
TOLERANCE_PIXELS = 2
PAINT_GRACE_SECONDS = 3.0  # a shown, placed frame without any visible child this long is reported as not painted

_GWL_STYLE, _GWL_EXSTYLE = -16, -20
_STRIPPED_STYLE = 0x00C00000 | 0x00040000 | 0x00080000 | 0x00020000 | 0x00010000  # caption, frame, menu, min, max
_WS_EX_TOOLWINDOW, _WS_EX_APPWINDOW = 0x80, 0x40000
_SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOZORDER, _SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
_SWP_SHOWWINDOW, _SWP_HIDEWINDOW, _SWP_ASYNCWINDOWPOS = 0x40, 0x80, 0x4000
_GW_HWNDPREV = 3
_SMTO_ABORTIFHUNG, _WM_NULL = 0x2, 0x0


class Native(Protocol):
    """Everything the host needs from the window system, so the logic can be tested without one."""

    def editor_windows(self, pid: int) -> list[int]: ...
    def class_name(self, handle: int) -> str: ...
    def owner_pid(self, handle: int) -> int: ...
    def is_top_level(self, handle: int) -> bool: ...
    def responds(self, handle: int, milliseconds: int) -> bool: ...
    def prepare(self, handle: int) -> None: ...
    def shell_minimized(self, shell: int) -> bool: ...
    def client_origin(self, shell: int) -> tuple[int, int]: ...
    def client_width(self, shell: int) -> int: ...
    def geometry(self, handle: int) -> tuple[int, int, int, int, bool]: ...
    def window_above(self, shell: int) -> int: ...
    def foreground(self) -> int: ...
    def raise_shell(self, shell: int, below: int) -> None: ...
    def place(self, handle: int, shell: int, x: int, y: int, width: int, height: int, show: bool) -> None: ...
    def hide(self, handle: int) -> None: ...
    def painted(self, handle: int) -> bool: ...


class Win32Native:
    def __init__(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hwnd = wintypes.HWND
        user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
        user32.GetWindowThreadProcessId.argtypes = [hwnd, ctypes.POINTER(wintypes.DWORD)]
        user32.GetClassNameW.argtypes = [hwnd, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindow.argtypes, user32.GetWindow.restype = [hwnd, wintypes.UINT], hwnd
        user32.GetParent.argtypes, user32.GetParent.restype = [hwnd], hwnd
        user32.IsIconic.argtypes = [hwnd]
        user32.GetForegroundWindow.restype = hwnd
        user32.IsWindowVisible.argtypes = [hwnd]
        user32.EnumChildWindows.argtypes = [hwnd, ctypes.c_void_p, wintypes.LPARAM]
        user32.GetWindowRect.argtypes = [hwnd, ctypes.POINTER(wintypes.RECT)]
        user32.IsWindow.argtypes = [hwnd]
        user32.GetClientRect.argtypes = [hwnd, ctypes.POINTER(wintypes.RECT)]
        user32.ClientToScreen.argtypes = [hwnd, ctypes.POINTER(wintypes.POINT)]
        user32.GetWindowLongW.argtypes, user32.GetWindowLongW.restype = [hwnd, ctypes.c_int], ctypes.c_long
        user32.SetWindowLongW.argtypes = [hwnd, ctypes.c_int, ctypes.c_long]
        integer = ctypes.c_int
        user32.SetWindowPos.argtypes = [hwnd, hwnd, integer, integer, integer, integer, wintypes.UINT]
        user32.SendMessageTimeoutW.argtypes = [
            hwnd, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        user32.SendMessageTimeoutW.restype = ctypes.c_size_t
        self._user32: Any = user32

    def editor_windows(self, pid: int) -> list[int]:
        found: list[int] = []

        def visit(handle: int, _: int) -> bool:
            if self.owner_pid(handle) == pid:
                found.append(int(handle))
            return True

        callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit)
        self._user32.EnumWindows(callback, 0)
        return found

    def owner_pid(self, handle: int) -> int:
        process = wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(process))
        return int(process.value)

    def class_name(self, handle: int) -> str:
        buffer = ctypes.create_unicode_buffer(128)
        self._user32.GetClassNameW(wintypes.HWND(handle), buffer, 128)
        return buffer.value

    def is_top_level(self, handle: int) -> bool:
        return not self._user32.GetParent(wintypes.HWND(handle))

    def responds(self, handle: int, milliseconds: int) -> bool:
        if not self._user32.IsWindow(wintypes.HWND(handle)):
            return False
        result = ctypes.c_size_t()
        return bool(self._user32.SendMessageTimeoutW(
            wintypes.HWND(handle), _WM_NULL, 0, 0, _SMTO_ABORTIFHUNG, milliseconds, ctypes.byref(result)
        ))

    def prepare(self, handle: int) -> None:
        window = wintypes.HWND(handle)
        style = self._user32.GetWindowLongW(window, _GWL_STYLE)
        self._user32.SetWindowLongW(window, _GWL_STYLE, style & ~_STRIPPED_STYLE)
        extended = self._user32.GetWindowLongW(window, _GWL_EXSTYLE)
        self._user32.SetWindowLongW(window, _GWL_EXSTYLE, (extended | _WS_EX_TOOLWINDOW) & ~_WS_EX_APPWINDOW)

    def shell_minimized(self, shell: int) -> bool:
        return bool(self._user32.IsIconic(wintypes.HWND(shell)))

    def client_origin(self, shell: int) -> tuple[int, int]:
        point = wintypes.POINT(0, 0)
        self._user32.ClientToScreen(wintypes.HWND(shell), ctypes.byref(point))
        return int(point.x), int(point.y)

    def client_width(self, shell: int) -> int:
        rectangle = wintypes.RECT()
        self._user32.GetClientRect(wintypes.HWND(shell), ctypes.byref(rectangle))
        return int(rectangle.right - rectangle.left)

    def geometry(self, handle: int) -> tuple[int, int, int, int, bool]:
        """Where the window is and whether it is shown. Reading does not wait for the editor."""
        rectangle = wintypes.RECT()
        self._user32.GetWindowRect(wintypes.HWND(handle), ctypes.byref(rectangle))
        shown = bool(self._user32.IsWindowVisible(wintypes.HWND(handle)))
        return (
            int(rectangle.left), int(rectangle.top), int(rectangle.right - rectangle.left),
            int(rectangle.bottom - rectangle.top), shown,
        )

    def window_above(self, shell: int) -> int:
        return int(self._user32.GetWindow(wintypes.HWND(shell), _GW_HWNDPREV) or 0)

    def foreground(self) -> int:
        return int(self._user32.GetForegroundWindow() or 0)

    def raise_shell(self, shell: int, below: int) -> None:
        """Puts the application window directly under the editor, which has been brought to the front by the person.
        Asynchronous, like every move here: it returns at once."""
        flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_ASYNCWINDOWPOS
        self._user32.SetWindowPos(wintypes.HWND(shell), wintypes.HWND(below), 0, 0, 0, 0, flags)

    def place(self, handle: int, shell: int, x: int, y: int, width: int, height: int, show: bool) -> None:
        # Directly above the application window and below whatever lies above it, so another program that is in
        # front of the application stays in front of the editor too.
        above = self._user32.GetWindow(wintypes.HWND(shell), _GW_HWNDPREV)
        if above and int(above) == handle:
            above = self._user32.GetWindow(wintypes.HWND(handle), _GW_HWNDPREV)
        # Showing is the editor's own step (UNO setVisible) unless it was already shown and only hidden for an overlay.
        flags = _SWP_NOACTIVATE | _SWP_ASYNCWINDOWPOS | (_SWP_SHOWWINDOW if show else 0)
        self._user32.SetWindowPos(wintypes.HWND(handle), above or None, x, y, width, height, flags)

    def painted(self, handle: int) -> bool:
        """True when the editor frame has at least one visible child window with an area (something is drawn in it)."""
        found = False

        def visit(child: int, _: int) -> bool:
            nonlocal found
            if self._user32.IsWindowVisible(wintypes.HWND(child)):
                rect = wintypes.RECT()
                if self._user32.GetWindowRect(wintypes.HWND(child), ctypes.byref(rect)) and (
                    rect.right - rect.left > 0 and rect.bottom - rect.top > 0
                ):
                    found = True
                    return False
            return True

        callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit)
        self._user32.EnumChildWindows(wintypes.HWND(handle), callback, 0)
        return found

    def hide(self, handle: int) -> None:
        flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_HIDEWINDOW | _SWP_ASYNCWINDOWPOS
        self._user32.SetWindowPos(wintypes.HWND(handle), None, 0, 0, 0, 0, flags)


@dataclass
class _Shared:
    state: HostState = HostState.WAITING
    reason: str = ""
    region: Region | None = None
    overlay_open: bool = False
    unresponsive_since: float | None = None
    worker_tick: float = 0.0
    placed: bool = False
    seen_shown: bool = False
    unpainted_since: float | None = None


class WindowsEditorHost(EditorHost):
    """Follows one restricted editor process. `editor_pid` returns the current process id, or None once it ended."""

    def __init__(
        self, shell_handle: Callable[[], int | None], editor_pid: Callable[[], int | None],
        native: Native | None = None, clock: Callable[[], float] = time.monotonic,
        attach_timeout: float = ATTACH_TIMEOUT_SECONDS, unresponsive_after: float = UNRESPONSIVE_AFTER_SECONDS,
    ) -> None:
        self._shell_handle, self._editor_pid, self._clock = shell_handle, editor_pid, clock
        self._native: Native = native if native is not None else Win32Native()
        self._attach_timeout, self._unresponsive_after = attach_timeout, unresponsive_after
        self._shared = _Shared()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.adopted: int | None = None
        self._expected: int | None = None
        self._last_post = float("-inf")
        self._last_raise = float("-inf")

    def start(self) -> None:
        if self._thread is not None:
            return
        with self._lock:
            self._shared.worker_tick = self._clock()
        self._thread = threading.Thread(target=self._run, name="editor-host", daemon=True)
        self._thread.start()

    def expect_window(self, handle: int) -> None:
        self._expected = handle

    def set_region(self, region: Region) -> None:
        with self._lock:
            self._shared.region = region

    def set_overlay_open(self, overlay_open: bool) -> None:
        with self._lock:
            self._shared.overlay_open = bool(overlay_open)

    def status(self) -> HostStatus:
        with self._lock:
            shared, now = self._shared, self._clock()
            if shared.state in (HostState.READY, HostState.WAITING) and now - shared.worker_tick > WORKER_STALL_SECONDS:
                # The thread is stuck inside a call that the editor does not answer: the same condition, seen from here.
                since = shared.unresponsive_since if shared.unresponsive_since is not None else shared.worker_tick
                return HostStatus(HostState.UNRESPONSIVE, "editor_not_answering", now - since, shared.placed)
            seconds = 0.0 if shared.unresponsive_since is None else now - shared.unresponsive_since
            painted = shared.unpainted_since is None or now - shared.unpainted_since < PAINT_GRACE_SECONDS
            return HostStatus(
                shared.state, shared.reason, seconds if shared.state is HostState.UNRESPONSIVE else 0.0, shared.placed,
                painted,
            )

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            if self._shared.state not in (HostState.FAILED,):
                self._shared.state, self._shared.reason = HostState.CLOSED, "stopped"
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)  # bounded; the thread is a daemon and may be inside a call the editor ignores

    def _set(self, state: HostState, reason: str = "") -> None:
        with self._lock:
            if self._shared.state is HostState.CLOSED:
                return
            self._shared.state, self._shared.reason = state, reason

    # --- the worker thread -------------------------------------------------------------------------------------

    def _run(self) -> None:
        started = self._clock()
        last: tuple[int, ...] | None = None
        try:
            while not self._stop.is_set():
                with self._lock:
                    self._shared.worker_tick = self._clock()
                pid = self._editor_pid()
                if pid is None:
                    self._set(HostState.CLOSED, "editor_ended")
                    return
                if self.adopted is None:
                    self.adopted = self._find_editor_window(pid)
                    if self.adopted is None:
                        if self._clock() - started > self._attach_timeout:
                            self._set(HostState.FAILED, "editor_window_not_found")
                            return
                        self._stop.wait(POLL_SECONDS / 5)
                        continue
                    if not self._native.responds(self.adopted, 2000):
                        self.adopted = None
                        self._stop.wait(POLL_SECONDS)
                        continue
                    if self._native.geometry(self.adopted)[4]:
                        # Visible already (an editor started with its document): hidden before anything else, and
                        # shown again once it lies in the right place.
                        with self._lock:
                            self._shared.seen_shown = True
                        with contextlib.suppress(OSError):
                            self._native.hide(self.adopted)
                    self._native.prepare(self.adopted)
                last = self._step(self.adopted, last)
                self._stop.wait(POLL_SECONDS)
        except OSError:
            self._set(HostState.FAILED, "native_error")

    def _find_editor_window(self, pid: int) -> int | None:
        """Only a top-level window of the editor process that this application started, with the editor's class."""
        shell = self._shell_handle()
        for handle in self._native.editor_windows(pid):
            if handle == shell or not self._native.is_top_level(handle):
                continue
            if self._expected is not None and handle != self._expected:
                continue  # Impress has more than one frame window; only the document's own is placed
            if self._native.owner_pid(handle) != pid or self._native.class_name(handle) != EDITOR_WINDOW_CLASS:
                continue
            return handle
        return None

    def _step(self, handle: int, last: tuple[int, ...] | None) -> tuple[int, ...] | None:
        shell = self._shell_handle()
        answering = self._native.responds(handle, PROBE_MILLISECONDS)
        now = self._clock()
        with self._lock:
            region, overlay = self._shared.region, self._shared.overlay_open
            if answering:
                self._shared.unresponsive_since = None
                if self._shared.state is HostState.UNRESPONSIVE:
                    self._shared.state, self._shared.reason = HostState.READY, ""
            else:
                if self._shared.unresponsive_since is None:
                    self._shared.unresponsive_since = now
                if now - self._shared.unresponsive_since >= self._unresponsive_after:
                    self._shared.state, self._shared.reason = HostState.UNRESPONSIVE, "editor_not_answering"
        if shell is None or region is None or region.empty:
            return last
        _, _, _, _, shown = geometry = self._native.geometry(handle)
        if overlay or self._native.shell_minimized(shell):
            if shown and answering and self._may_post(now):
                self._native.hide(handle)
            return (-1,)
        if not answering:
            # Nothing is posted to an editor that does not answer: a long freeze must not build up a queue of moves.
            return last
        origin_x, origin_y = self._native.client_origin(shell)
        viewport = self._native.client_width(shell)
        scale = viewport / region.viewport_width if viewport > 0 else 1.0
        wanted = (
            origin_x + round(region.x * scale), origin_y + round(region.y * scale),
            max(1, round(region.width * scale)), max(1, round(region.height * scale)),
        )
        above = self._native.window_above(shell)
        if (
            above != handle and shown and self._native.foreground() == handle
            and now - self._last_raise >= REPOST_SECONDS
        ):
            # The person clicked into the editor: the application window comes forward with it, not left behind.
            self._last_raise = now
            self._native.raise_shell(shell, handle)
        positioned = all(abs(a - b) <= TOLERANCE_PIXELS for a, b in zip(geometry[:4], wanted, strict=True))
        with self._lock:
            self._shared.placed = positioned
            self._shared.seen_shown = self._shared.seen_shown or shown
            was_shown = self._shared.seen_shown
        in_place = shown and positioned
        if in_place and not overlay:
            drawn = self._native.painted(handle)
            with self._lock:
                if drawn:
                    self._shared.unpainted_since = None
                elif self._shared.unpainted_since is None:
                    self._shared.unpainted_since = now
        # The window above the application is part of the key: another program coming in front must be followed.
        # A window that was shown before and is hidden now (an overlay just closed) is shown again here; a window that
        # has never been shown is revealed by the editor itself, once it lies in the right place.
        if (not positioned or last != (above,) or (was_shown and not shown)) and self._may_post(now):
            self._native.place(handle, shell, *wanted, was_shown)
        if in_place:
            if self.status().state is HostState.WAITING:
                self._set(HostState.READY)
            return (above,)
        return last

    def _may_post(self, now: float) -> bool:
        if now - self._last_post < REPOST_SECONDS:
            return False
        self._last_post = now
        return True
