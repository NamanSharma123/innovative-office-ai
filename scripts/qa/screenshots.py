"""Pictures of the REAL desktop window. Developer tool; never packaged.

    $env:PYTHONPATH = "apps\\backend;apps\\desktop"
    .venv\\Scripts\\python.exe scripts\\qa\\screenshots.py <output folder> <route,route,...> [WxH@scale:theme ...]

`1366x768@125:dark` means: the layout a 1366 by 768 screen at 125% scaling gives, in the dark theme. The window is sized
to that many layout pixels on this computer's own scaling. Only the application's window is captured (PrintWindow), so
nothing else on the screen can end up in a picture. The pictures also record whether any page scrolls sideways.
"""

import ctypes
import json
import os
import shutil
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

import django

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "apps" / "frontend" / "dist"
TITLE = "Innovative Office AI"


def capture(hwnd: int, target: Path) -> None:
    """The client area of one window, drawn by the window itself."""
    from PIL import Image

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    for function in (user32.GetDC, gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap, gdi32.SelectObject):
        function.restype = ctypes.c_void_p
    user32.GetDC.argtypes = (ctypes.c_void_p,)
    user32.ReleaseDC.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    user32.PrintWindow.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint)
    gdi32.CreateCompatibleDC.argtypes = (ctypes.c_void_p,)
    gdi32.CreateCompatibleBitmap.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_int)
    gdi32.SelectObject.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    gdi32.GetDIBits.argtypes = (
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
    )
    gdi32.DeleteObject.argtypes = (ctypes.c_void_p,)
    gdi32.DeleteDC.argtypes = (ctypes.c_void_p,)

    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    width, height = rect.right, rect.bottom
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    gdi32.SelectObject(memory, bitmap)
    user32.PrintWindow(hwnd, memory, 1 | 2)  # client area only, including GPU-drawn content
    header = (ctypes.c_int32 * 10)(40, width, -height, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
    pixels = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(memory, bitmap, 0, height, pixels, header, 0)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory)
    user32.ReleaseDC(None, screen)
    Image.frombuffer("RGB", (width, height), pixels.raw, "raw", "BGRX", 0, 1).save(target)


def main(out: Path, routes: list[str], views: list[str]) -> int:
    from ioai_launcher.shell import run_desktop

    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="ioai-shots-"))
    report: list[dict[str, Any]] = []
    errors: list[str] = []

    def inspect(state: Any, session: Any) -> None:
        def js(code: str) -> Any:
            return state.window.run_js(code)

        try:
            ready = "document.querySelector('.status-badge')?.textContent === 'Local service ready'"
            deadline = time.monotonic() + 60
            while not js(ready) and time.monotonic() < deadline:
                time.sleep(0.1)
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, TITLE)
            dpi = user32.GetDpiForWindow(hwnd) / 96
            for view in views:
                size, theme = view.split(":")
                pixels, scale = size.split("@")
                width, height = (round(int(value) * 100 / int(scale)) for value in pixels.split("x"))
                # Frame size is measured, so that the layout area is exactly the one asked for.
                outer, inner = wintypes.RECT(), wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(outer))
                user32.GetClientRect(hwnd, ctypes.byref(inner))
                extra_x = (outer.right - outer.left) - inner.right
                extra_y = (outer.bottom - outer.top) - inner.bottom
                user32.SetWindowPos(hwnd, None, 0, 0, round(width * dpi) + extra_x, round(height * dpi) + extra_y, 0x14)
                js(f"document.documentElement.dataset.theme = '{theme}'; true")
                for route in routes:
                    js(f"location.hash = '#/{route}'; true")
                    deadline = time.monotonic() + 40
                    busy = "/Checking |Loading screen|Reading the |Measuring/.test(document.body.innerText)"
                    time.sleep(0.7)
                    while js(busy) and time.monotonic() < deadline:
                        time.sleep(0.25)
                    time.sleep(0.5)
                    name = f"{route}-{pixels}-{scale}-{theme}.png"
                    capture(hwnd, out / name)
                    sideways = js(
                        "(() => { const m = document.querySelector('main'); "
                        "return Math.max(m.scrollWidth - m.clientWidth, "
                        "document.documentElement.scrollWidth - innerWidth); })()"
                    )
                    report.append({"file": name, "layout": js("innerWidth + 'x' + innerHeight"),
                                   "sideways_overflow_px": sideways})
        except Exception as failure:  # recorded, and the script exits 1
            errors.append(f"{type(failure).__name__}: {failure}".replace(session.token, "[token]"))
        finally:
            state.window.destroy()

    code, startup_failure = run_desktop(work / "data", UI, inspector=inspect)
    shutil.rmtree(work, ignore_errors=True)
    (out / "views.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    overflow = [item["file"] for item in report if item["sideways_overflow_px"] > 1]
    print(f"{len(report)} pictures; sideways overflow: {overflow or 'none'}; errors: {errors or 'none'}")
    return 1 if errors or code or startup_failure or not report else 0


if __name__ == "__main__":
    django.setup()
    sys.exit(main(Path(sys.argv[1]).resolve(), sys.argv[2].split(","), sys.argv[3:] or ["1366x768@100:light"]))
