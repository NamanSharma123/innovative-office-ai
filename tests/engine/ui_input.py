"""TEST HELPERS: real keyboard input into a real window, with a check that the window really has the focus.

This takes the keyboard of the person at the computer for a few seconds, so the tests that use it run only when
IOAI_INTERACTIVE_TESTS=1 is set. Every send is preceded by a check that the foreground window belongs to the
expected process; if it does not, nothing is sent (a stray keystroke must never reach another program).
"""

import ctypes
import sys
import time
from ctypes import wintypes
from typing import Any

import pytest

if sys.platform != "win32":
    pytest.skip("NOT RUN: drives real windows of the Windows editor", allow_module_level=True)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "enter": 0x0D, "tab": 0x09, "end": 0x23, "home": 0x24, "esc": 0x1B,
      "left": 0x25, "right": 0x27, "down": 0x28, "up": 0x26, "delete": 0x2E, "f2": 0x71, "f12": 0x7B}
ULONG_PTR = ctypes.c_size_t


class _KeyboardInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("extra", ULONG_PTR)]


class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ULONG_PTR)]


class _Union(ctypes.Union):
    _fields_ = [("ki", _KeyboardInput), ("mi", _MouseInput)]


class _Input(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _Union)]


def _send(*events: _Input) -> None:
    array = (_Input * len(events))(*events)
    if user32.SendInput(len(events), array, ctypes.sizeof(_Input)) != len(events):
        raise OSError("input was not accepted")


def _key(vk: int, up: bool) -> _Input:
    return _Input(1, _Union(ki=_KeyboardInput(vk, 0, KEYEVENTF_KEYUP if up else 0, 0, 0)))


def _unicode(char: str, up: bool) -> _Input:
    return _Input(1, _Union(ki=_KeyboardInput(0, ord(char), KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, 0)))


def foreground_process() -> int:
    handle = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    return int(pid.value)


def window_of(pids: set[int], title_part: str) -> int | None:
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle: int, _: int) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        if owner.value in pids and user32.IsWindowVisible(wintypes.HWND(handle)):
            text = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(wintypes.HWND(handle), text, 512)
            if title_part in text.value:
                found.append(handle)
        return True

    user32.EnumWindows(visit, 0)
    return found[0] if found else None


def focus(handle: int, pids: set[int], seconds: float = 8) -> bool:
    """Brings the window to the front (the usual attach-to-the-foreground-thread way) and confirms it got there."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        current = user32.GetForegroundWindow()
        mine = kernel32.GetCurrentThreadId()
        theirs = user32.GetWindowThreadProcessId(current, None)
        user32.AttachThreadInput(mine, theirs, True)
        user32.ShowWindow(wintypes.HWND(handle), 9)  # restore
        user32.SetForegroundWindow(wintypes.HWND(handle))
        user32.AttachThreadInput(mine, theirs, False)
        time.sleep(0.3)
        if foreground_process() in pids:
            return True
    return False


def type_text(text: str, pids: set[int], delay: float = 0.02) -> None:
    for char in text:
        if foreground_process() not in pids:
            raise PermissionError("the window lost the focus: nothing more is sent")
        if char in ("\n", "\t"):
            press("enter" if char == "\n" else "tab", pids=pids)
            continue
        _send(_unicode(char, False), _unicode(char, True))
        time.sleep(delay)


def press(*keys: str, pids: set[int]) -> None:
    """`press("ctrl", "s")`: holds the first keys down and taps the last."""
    if foreground_process() not in pids:
        raise PermissionError("the window lost the focus: nothing is sent")
    codes = [VK[key] if key in VK else ord(key.upper()) for key in keys]
    _send(*[_key(code, False) for code in codes], *[_key(code, True) for code in reversed(codes)])
    time.sleep(0.15)


def _render(handle: int) -> Any:
    """The window's OWN content, asked of the window itself (PrintWindow): nothing else on the screen can be in it."""
    from PIL import Image

    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    hwnd = wintypes.HWND
    user32.GetWindowDC.argtypes, user32.GetWindowDC.restype = [hwnd], wintypes.HDC
    user32.ReleaseDC.argtypes = [hwnd, wintypes.HDC]
    user32.PrintWindow.argtypes = [hwnd, wintypes.HDC, wintypes.UINT]
    gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes, gdi32.SelectObject.restype = [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
    ]
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd(handle), ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    window_dc = user32.GetWindowDC(hwnd(handle))
    memory = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    previous = gdi32.SelectObject(memory, bitmap)
    try:
        if not user32.PrintWindow(hwnd(handle), memory, 2):  # PW_RENDERFULLCONTENT
            raise OSError("the window could not be rendered")
        header = (ctypes.c_uint32 * 10)(40, width, -height, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(memory, bitmap, 0, height, buffer, header, 0)
        return Image.frombuffer("RGBA", (width, height), buffer.raw, "raw", "BGRA", 0, 1).convert("RGB")
    finally:
        gdi32.SelectObject(memory, previous)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(hwnd(handle), window_dc)


def capture_window(handle: int, path: str, *, inside: tuple[int, ...] = ()) -> None:
    """Saves a picture of ONE window, rendered by the window itself, never a copy of the screen: windows in front of
    it, and the rest of the desktop, cannot appear. `inside` are other windows (the embedded editor) that lie over it:
    each is rendered by itself too and placed where it is."""
    image = _render(handle)
    origin = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(handle), ctypes.byref(origin))
    for other in inside:
        rect = wintypes.RECT()
        user32.GetWindowRect(wintypes.HWND(other), ctypes.byref(rect))
        image.paste(_render(other), (rect.left - origin.left, rect.top - origin.top))
    image.save(path)
