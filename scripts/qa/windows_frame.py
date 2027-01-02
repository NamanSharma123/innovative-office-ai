"""The real WebView2 window as a person meets it: its title bar, the mouse pointer and an animation.

    python scripts/qa/windows_frame.py <folder for pictures>

The pointer is moved and pressed through Windows itself, so the window and the page get the same events as from a
mouse. No document is opened and no office engine is needed. Ends with 0 only if every check passed.
"""

import ctypes
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("apps/backend", "apps/desktop", "scripts/qa")]
UI = ROOT / "apps/frontend/dist"
RESTORE, FRAME, BUTTONS, PRESS, RELEASE = 9, 9, 5, 2, 4
ASK_ANIMATIONS, SET_ANIMATIONS = 0x1042, 0x1043
BUTTON = "main .button-quiet:not(:disabled),main .button:not(:disabled)"


class Visit:
    def __init__(self, state: Any, pictures: Path) -> None:
        from ctypes import wintypes

        import linux_frame

        self.state, self.pictures, self.shared, self.types = state, pictures, linux_frame, wintypes
        self.user = ctypes.windll.user32  # type: ignore[attr-defined,unused-ignore]
        self.handle = wintypes.HWND(state.window.native.Handle.ToInt64())
        self.failed, self.close_pressed = 0, False
        self.mouse = self  # the shared checks move the pointer by this name

    def check(self, name: str, passed: bool, detail: object = "") -> None:
        self.failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}: {detail}", flush=True)

    def js(self, body: str) -> str:
        return str(self.state.window.run_js(f"(()=>{{{body}}})()"))

    def until(self, body: str, seconds: float = 10) -> str:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            said = self.js(body)
            if said not in ("", "false", "null", "undefined", "None"):
                return said
            time.sleep(0.1)
        return ""

    def move(self, x: float, y: float) -> None:
        self.user.SetCursorPos(int(x), int(y))

    def click(self, x: float, y: float) -> None:
        self.move(x, y)
        time.sleep(0.2)
        for event in (PRESS, RELEASE):
            self.user.mouse_event(event, 0, 0, 0, 0)
            time.sleep(0.05)

    def bounds(self, kind: int) -> Any:
        place = self.types.RECT()
        found = ctypes.windll.dwmapi.DwmGetWindowAttribute(  # type: ignore[attr-defined,unused-ignore]
            self.handle, kind, ctypes.byref(place), ctypes.sizeof(place))
        if found:
            raise RuntimeError(f"Windows did not say where the window is ({found})")
        return place

    def places(self) -> dict[str, int]:
        """Where the page begins on the screen."""
        corner = self.types.POINT(0, 0)
        self.user.ClientToScreen(self.handle, ctypes.byref(corner))
        return {"left": corner.x, "top": corner.y}

    def picture(self, name: str) -> None:
        from PIL import ImageGrab

        place = self.bounds(FRAME)
        ImageGrab.grab((place.left, place.top, place.right, place.bottom)).save(self.pictures / f"{name}.png")

    def hover(self) -> None:
        where = self.places()
        ratio = float(self.js("return String(devicePixelRatio)"))
        for name, chosen in (("a screen in the menu", self.shared.LINKS),
                             ("a button", BUTTON),
                             ("an action", ".action-row,.document-tile")):
            if chosen == BUTTON:
                self.find_button()
            find = (f"const e=[...document.querySelectorAll('{chosen}')].find(e=>{{const r=e.getBoundingClientRect();"
                    "return r.width&&r.top>0&&r.bottom<innerHeight}); if(!e) return '';")
            spot = self.js(find + "const r=e.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2].join(' ')")
            if not spot:
                self.check(f"{name} changes under the pointer", False, "not on this screen")
                continue
            self.move(where["left"] + 2, where["top"] + 2)
            time.sleep(0.5)
            before = self.js(find + self.shared.LOOK)
            x, y = map(float, spot.split())
            self.move(where["left"] + x * ratio, where["top"] + y * ratio)
            time.sleep(0.5)
            under, after = self.js(find + "return String(e.matches(':hover'))"), self.js(find + self.shared.LOOK)
            self.check(f"{name} changes under the pointer", under == "true" and before != after,
                       f"{under} {before} -> {after}")
            if chosen == BUTTON:
                self.show("#/home")
        self.picture("frame-hover")

    def show(self, screen: str) -> None:
        self.js(f"location.hash='{screen}'; return ''")
        time.sleep(1)

    def find_button(self) -> None:
        """Without the editor component Home has no button that works, so the first screen that has one is taken."""
        links = "[...document.querySelectorAll('.sidebar a')]"
        screens = self.js(f"return {links}.map(e=>e.getAttribute('href')).join(' ')")
        for screen in screens.split():
            self.show(screen)
            if self.js(f"const e=document.querySelector('{BUTTON}'); if(!e) return '';"
                       "e.scrollIntoView({block:'center'}); return e.innerText.trim()||'-'"):
                time.sleep(0.5)
                print("the button is on", screen, flush=True)
                return

    def controls(self) -> None:
        for name, number, arrived in (("minimise", 0, self.user.IsIconic), ("maximise", 1, self.user.IsZoomed)):
            self.press(number)
            reached = bool(arrived(self.handle))
            if name == "maximise":
                self.picture("frame-maximized")
            self.user.ShowWindow(self.handle, RESTORE)
            time.sleep(1)
            back = not self.user.IsIconic(self.handle) and not self.user.IsZoomed(self.handle)
            self.check(f"its button to {name} works, and the window comes back", reached and back, (reached, back))
        self.close_pressed = True
        self.press(2)

    def press(self, number: int) -> None:
        """One of the three buttons Windows draws at the right of the title bar."""
        window, buttons = self.types.RECT(), self.bounds(BUTTONS)
        self.user.GetWindowRect(self.handle, ctypes.byref(window))
        width = (buttons.right - buttons.left) / 3
        self.click(window.left + buttons.left + width * (number + 0.5),
                   window.top + (buttons.top + buttons.bottom) / 2)
        time.sleep(1)

    def run(self) -> None:
        try:
            self.user.SetForegroundWindow(self.handle)
            self.until("return document.querySelector('.sidebar a[aria-current=page]')?'1':''")
            time.sleep(1)
            self.hover()
            self.shared.Visit.selected(self)  # type: ignore[arg-type]
            self.shared.Visit.animation(self)  # type: ignore[arg-type]
            self.controls()
        except Exception:
            self.failed += 1
            traceback.print_exc()
        finally:
            # Only if its own button did not close it.
            if not self.state.window.events.closed.wait(10):
                self.close_pressed = False
                self.state.window.destroy()


def main() -> int:
    from core.local_network import install

    install()
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
    import django

    django.setup()
    from ioai_launcher import shell

    pictures = Path(sys.argv[1]).resolve()
    pictures.mkdir(parents=True, exist_ok=True)
    visits: list[Visit] = []

    def look(state: Any, _session: Any) -> None:
        visits.append(Visit(state, pictures))
        visits[0].run()

    # A Windows server has animations switched off, and the page follows that. Switched on for this check only.
    system, before = ctypes.windll.user32, ctypes.c_int(1)  # type: ignore[attr-defined,unused-ignore]
    system.SystemParametersInfoW(ASK_ANIMATIONS, 0, ctypes.byref(before), 0)
    system.SystemParametersInfoW(SET_ANIMATIONS, 0, ctypes.c_void_p(1), 2)
    try:
        with tempfile.TemporaryDirectory(dir=Path.home().resolve(), ignore_cleanup_errors=True) as folder:
            ended = shell.run_desktop(Path(folder) / "profile", UI, inspector=look)
    finally:
        system.SystemParametersInfoW(SET_ANIMATIONS, 0, ctypes.c_void_p(before.value), 2)
    print("animations were on before this check:", bool(before.value), flush=True)
    if not visits:
        print("FAIL the page did not load:", ended, flush=True)
        return 1
    visits[0].check("its button to close works, and the application ends well",
                    visits[0].close_pressed and ended == (0, None), ended)
    return 1 if visits[0].failed else 0


if __name__ == "__main__":
    sys.exit(main())
