"""The real GTK window as a person meets it: its title bar, icon, mouse pointer, animations and a High-DPI screen.

    xvfb-run -a -s "-screen 0 2880x1800x24" dbus-run-session -- \\
        sh -c 'openbox & exec python scripts/qa/linux_frame.py <folder for pictures>'

The pointer is moved and pressed through the X server (XTest), so the window manager and the page get the same events
as from a mouse. Two starts: at the usual scale, then at twice the scale. No document is opened.
"""

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("apps/backend", "apps/desktop")]
UI = ROOT / "apps/frontend/dist"
SLOWEST_FRAME_MS = 50
LINKS = ".sidebar a:not([aria-current=page])"
LOOK = "const s=getComputedStyle(e); return [s.backgroundColor,s.borderTopColor,s.borderLeftColor].join(' ')"
# Opens the command palette by its key and notes, frame by frame, where its entrance animation has got to.
ENTRANCE = """
window.frames_seen = null;
document.dispatchEvent(new KeyboardEvent('keydown', {key:'k', ctrlKey:true, bubbles:true}));
const seen = []; const begun = performance.now(); let shown = 0;
const look = now => {
  const e = document.querySelector('.palette');
  if (e && !shown) shown = now;
  if (e) seen.push([now, Number(getComputedStyle(e).opacity)]);
  if (now - (shown || begun) < (shown ? 260 : 2000)) return requestAnimationFrame(look);
  window.frames_seen = JSON.stringify(seen);
  e?.querySelector('input')?.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
};
requestAnimationFrame(look); return 'begun'"""


class Mouse:
    def __init__(self) -> None:
        self.x = ctypes.CDLL("libX11.so.6")
        self.test = ctypes.CDLL("libXtst.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.display = ctypes.c_void_p(self.x.XOpenDisplay(None))

    def move(self, x: float, y: float) -> None:
        self.test.XTestFakeMotionEvent(self.display, -1, int(x), int(y), 0)
        self.x.XFlush(self.display)

    def click(self, x: float, y: float) -> None:
        self.move(x, y)
        time.sleep(0.1)
        for down in (1, 0):
            self.test.XTestFakeButtonEvent(self.display, 1, down, 0)
            self.x.XFlush(self.display)
            time.sleep(0.05)


class Visit:
    def __init__(self, gtk: Any, view: Any, scale: int, pictures: Path) -> None:
        self.gtk, self.view, self.scale, self.pictures = gtk, view, scale, pictures
        self.mouse, self.failed = Mouse(), 0

    def check(self, name: str, passed: bool, detail: object = "") -> None:
        self.failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}" + (f": {detail}" if detail != "" else ""), flush=True)

    def main(self, work: Any) -> Any:
        """Runs in the window's own loop; GTK may not be used from another thread."""
        done, answer = threading.Event(), []

        def once() -> bool:
            try:
                answer.append(work())
            finally:
                done.set()
            return False

        self.gtk.glib.idle_add(once)
        if not done.wait(15) or not answer:
            raise RuntimeError("the window did not answer")
        return answer[0]

    def js(self, body: str) -> str:
        done, answer = threading.Event(), []

        def finished(view: Any, result: Any, *_: Any) -> None:
            try:
                answer.append(str(view.evaluate_javascript_finish(result).to_string()))
            finally:
                done.set()

        self.main(lambda: self.view.webview.evaluate_javascript(
            f"(()=>{{{body}}})()", -1, None, None, None, finished, None))
        if not done.wait(15) or not answer:
            raise RuntimeError("the page did not answer")
        return answer[0]

    def until(self, body: str, seconds: float = 10) -> str:
        end, said = time.monotonic() + seconds, ""
        while time.monotonic() < end:
            said = self.js(body)
            if said not in ("", "false", "null", "undefined"):
                return said
            time.sleep(0.1)
        return ""

    def places(self) -> dict[str, float]:
        """The window on the screen, in the screen's own pixels."""
        def read() -> dict[str, float]:
            window = self.view.window.get_window()
            frame, (_, left, top) = window.get_frame_extents(), window.get_origin()
            size = {"left": left, "top": top, "frame_left": frame.x, "frame_top": frame.y,
                    "frame_right": frame.x + frame.width}
            return {name: value * self.scale for name, value in size.items()}
        return dict(self.main(read))

    def state(self) -> str:
        if self.view.pywebview_window.events.closed.is_set():
            return "closed"

        def read() -> str:
            window = self.view.window.get_window()
            if window is None:
                return "closed"
            kinds = self.gtk.Gdk.WindowState
            now = window.get_state()
            return "iconified" if now & kinds.ICONIFIED else "maximized" if now & kinds.MAXIMIZED else "normal"
        return str(self.main(read))

    def picture(self, name: str) -> None:
        def take() -> bool:
            root = self.gtk.Gdk.get_default_root_window()
            found = self.gtk.Gdk.pixbuf_get_from_window(root, 0, 0, root.get_width(), root.get_height())
            return bool(found.savev(str(self.pictures / f"{name}.png"), "png", [], []))
        self.main(take)

    # --- what is looked at ------------------------------------------------------------------------------------------

    def density(self) -> None:
        told = json.loads(self.js("""const i=[...document.images].filter(e=>e.width);
            return JSON.stringify({ratio:devicePixelRatio, wide:document.documentElement.scrollWidth-innerWidth,
              width:innerWidth, blurred:i.filter(e=>!/svg/.test(e.currentSrc)&&e.naturalWidth<e.width*devicePixelRatio)
              .map(e=>e.currentSrc), images:i.length})"""))
        self.check(f"scale {self.scale}: the page draws with every pixel of the screen",
                   told["ratio"] == self.scale and told["wide"] <= 0, told)
        self.check(f"scale {self.scale}: no picture is stretched", told["images"] > 0 and not told["blurred"], told)

    def hover(self) -> None:
        where = self.places()
        for name, chosen in (("a screen in the menu", LINKS), ("a button", ".button-quiet:not(:disabled)"),
                             ("an action", ".action-row,.document-tile")):
            find = (f"const e=[...document.querySelectorAll('{chosen}')].find(e=>{{const r=e.getBoundingClientRect();"
                    "return r.width&&r.top>0&&r.bottom<innerHeight}); if(!e) return '';")
            spot = self.js(find + "const r=e.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2].join(' ')")
            if not spot:
                self.check(f"{name} changes under the pointer", False, "not on this screen")
                continue
            self.mouse.move(where["left"] + 2, where["top"] + 2)
            time.sleep(0.5)
            before = self.js(find + LOOK)
            x, y = map(float, spot.split())
            self.mouse.move(where["left"] + x * self.scale, where["top"] + y * self.scale)
            time.sleep(0.5)
            under, after = self.js(find + "return e.matches(':hover')"), self.js(find + LOOK)
            self.check(f"{name} changes under the pointer", under == "true" and before != after,
                       f"{under} {before} -> {after}")
        self.picture("hover")

    def selected(self) -> None:
        look = ("const on=document.querySelectorAll('.sidebar a[aria-current=page]'),"
                f"off=document.querySelector('{LINKS}'); if(on.length!==1||!off) return '';"
                "const c=e=>{const s=getComputedStyle(e); return s.backgroundColor+s.color+s.fontWeight};"
                "return JSON.stringify([on[0].innerText.trim(), c(on[0])!==c(off)])")
        names = []
        for page in ("home", "settings"):
            where = self.places()
            self.mouse.move(where["left"] + 2, where["top"] + 2)
            self.js(f"location.hash='#/{page}'; return 1")
            time.sleep(1)
            names.append(json.loads(self.until(look) or '["", false]'))
        self.check("one screen in the menu is marked, and the mark moves",
                   all(name and differs for name, differs in names) and names[0][0] != names[1][0], names)

    def animation(self) -> None:
        gaps, steps = [], []
        for _ in range(10):
            self.js(ENTRANCE)
            seen = json.loads(self.until("return window.frames_seen||''") or "[]")
            moving = [now for now, opacity in seen if 0 < opacity < 1]
            steps.append(len(moving))
            gaps += [later - sooner for sooner, later in zip(moving, moving[1:], strict=False)]
            time.sleep(0.3)
        gaps.sort()
        slowest = gaps[int(len(gaps) * 0.95)] if gaps else 0
        self.check(f"an entrance animation is drawn in many steps, 95 in 100 within {SLOWEST_FRAME_MS} ms",
                   min(steps) >= 3 and 0 < slowest <= SLOWEST_FRAME_MS, f"steps {steps}, p95 {slowest:.0f} ms")

    def icon(self) -> None:
        def read() -> tuple[int, str]:
            icon = self.view.window.get_icon()
            return (icon.get_width() if icon else 0), str(self.gtk.glib.get_prgname())
        width, name = self.main(read)
        self.check("the window carries the application's icon and the name of its menu entry",
                   width >= 48 and name == "innovative-office-ai-preview", f"{width} pixels, {name}")

    def controls(self) -> None:
        """Presses along the title bar from left to right, as someone who does not know where the buttons are."""
        found: list[str] = []
        where = self.places()
        self.check("the window has a title bar", where["top"] - where["frame_top"] >= 10, where)
        x = where["frame_right"] - 100
        while "closed" not in found and x < where["frame_right"]:
            self.mouse.click(x, (where["top"] + where["frame_top"]) / 2)
            time.sleep(0.9)  # longer than a double click
            now = self.state()
            if now == "normal":
                x += 4
                continue
            found.append(now)
            if now == "maximized":
                time.sleep(0.5)
                self.picture("maximized")
                self.main(lambda: self.view.window.unmaximize())
            elif now == "iconified":
                self.main(lambda: (self.view.window.deiconify(), self.view.window.present()))
            time.sleep(1)
            if now != "closed" and self.state() != "normal":
                found.append(f"still {now}")
                break
            x += 20  # past this button
        self.check("its buttons minimise, maximise and close the window", found == ["iconified", "maximized", "closed"],
                   found)

    def run(self) -> None:
        try:
            self.until("return document.querySelector('.sidebar a[aria-current=page]')?1:''")
            time.sleep(1)
            self.density()
            self.picture(f"frame-{self.scale}")
            self.js("location.hash='#/settings'; return 1")
            self.until("return document.querySelectorAll('input[name=theme]').length===3?1:''")
            self.js("document.querySelectorAll('input[name=theme]')[2].click(); return 1")
            self.check(f"scale {self.scale}: the theme changes at once", self.until(
                "return document.documentElement.dataset.theme==='dark' && document.body.innerText.includes("
                "'This choice is saved.')?1:''") != "")
            self.js("location.hash='#/home'; return 1")
            time.sleep(1)
            if self.scale == 1:
                self.icon()
                self.hover()
                self.selected()
                self.animation()
                self.controls()
        except Exception:
            self.failed += 1
            traceback.print_exc()
        finally:
            if not self.view.pywebview_window.events.closed.is_set():
                self.gtk.glib.idle_add(self.view.window.destroy)


def visit(scale: int, pictures: Path) -> int:
    from ioai_launcher import linux_window

    visits: list[Visit] = []
    threads: list[threading.Thread] = []
    factory = linux_window._guarded_view

    def observed(gtk: Any, soup: Any, session: Any, state: Any) -> Any:
        class Watched(factory(gtk, soup, session, state)):  # type: ignore[misc]
            def on_load_finish(self, view: Any, status: Any) -> None:
                super().on_load_finish(view, status)
                if state["loaded"] and not visits:
                    visits.append(Visit(gtk, self, scale, pictures))
                    threads.append(threading.Thread(target=visits[0].run, daemon=True))
                    threads[0].start()
        return Watched

    linux_window._guarded_view = observed
    data = Path.home() / ".ioai-gtk-preview"  # the folder of the installed window; this home is only for the check
    data.mkdir(mode=0o700)
    code = linux_window.run_desktop(data, UI)
    for thread in threads:
        thread.join(20)  # the last check says its result after the window has closed
        if thread.is_alive():
            visits[0].check("the checks came to their end", False, "still waiting")
    cache = Path(os.environ["XDG_CACHE_HOME"]) / "innovative-office-ai"
    left = sorted(path.name for path in (cache / "tmp").glob("*")) if cache.is_dir() else ["no cache folder"]
    verdict = "FAIL" if left else "PASS"
    print(f"{verdict} scale {scale}: XDG_CACHE_HOME was used and holds no temporary files: {left}")
    chosen = Path(os.environ["XDG_CONFIG_HOME"]) / "innovative-office-ai" / "settings.json"
    theme = json.loads(chosen.read_text())["theme"] if chosen.is_file() else "no file"
    kept = theme == "dark" and chosen.stat().st_mode & 0o077 == 0 and not (data / "settings.json").exists()
    verdict = "PASS" if kept else "FAIL"
    print(f"{verdict} scale {scale}: a changed setting is in XDG_CONFIG_HOME, closed to others: {theme}")
    print(f"scale {scale}: window ended with {code}", flush=True)
    return 0 if code == (0, None) and visits and not visits[0].failed and not left and kept else 1


def main() -> int:
    if sys.argv[1] == "--visit":
        from core.local_network import install

        install()
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
        import django

        django.setup()
        os.umask(0o077)
        return visit(int(sys.argv[2]), Path(sys.argv[3]))
    pictures = Path(sys.argv[1]).resolve()
    pictures.mkdir(parents=True, exist_ok=True)
    failed = 0
    for scale in (1, 2):
        with tempfile.TemporaryDirectory(dir=Path.home()) as home:
            Path(home).chmod(0o700)
            failed += subprocess.run(  # noqa: S603 - this script
                [sys.executable, __file__, "--visit", str(scale), str(pictures)], check=False, timeout=150,
                env={**os.environ, "HOME": home, "GDK_SCALE": str(scale), "GDK_BACKEND": "x11",
                     "XDG_CACHE_HOME": f"{home}/own-cache", "XDG_CONFIG_HOME": f"{home}/own-config"}).returncode != 0
    print("starts that failed:", failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
