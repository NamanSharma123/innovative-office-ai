"""The editors in the real WebView2 window, with the real engine. Sample text only.

    python scripts/qa/windows_editor_window.py <folder of fetch_office_engine_windows.py>
        [tour|live|commands|more|settings|perf|start]

The same steps as on Linux. Printing goes to "Microsoft Print to PDF" and a file of this check, without the dialog.
Ends with 0 only if every step passed.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("apps/backend", "apps/desktop", "scripts/qa")]
UI = ROOT / "apps/frontend/dist"


def check(engine: Path, folder: Path, mode: str) -> int:
    import desktop_resources
    import editor_tour
    import linux_editor_window as shared
    import psutil

    from core import document_views
    from engine import mac_documents, windows_bundle
    from ioai_launcher import ahead, shell, windows_editor

    mac_documents.paths = lambda: windows_bundle.packaged(engine)
    steps = {
        "tour": lambda: shared.editing() + editor_tour.ribbon_tour() + shared.saving(),
        "live": lambda: editor_tour.live_steps() + shared.printing(),
        "commands": editor_tour.command_steps, "more": editor_tour.more_steps,
        "settings": editor_tour.settings_steps, "perf": editor_tour.perf_tour,
        "start": lambda: editor_tour.start_steps("IOAI_LAST" in os.environ),
    }[mode]()
    stem = "starter" if mode == "settings" else "sample"
    saved, paper = folder / "sample.docx", folder / "printed.pdf"
    helpers = editor_tour.JS + editor_tour.LIVE + (editor_tour.SETTINGS if mode in ("settings", "start") else "")
    seconds = 45 if mode == "perf" else shared.STEP_SECONDS
    failed: list[str] = []
    asked: list[str] = []
    measure = desktop_resources.Notes()
    if mode == "live":
        from PIL import Image

        Image.new("RGB", (120, 80), "#407be2").save(folder / "test.png")

    def to_file(window: Any, document: Any, pages: int) -> bool:
        document.PrinterSettings.PrinterName = "Microsoft Print to PDF"
        if not document.PrinterSettings.IsValid:
            failed.append("NOT RUN: this computer has no printer to a PDF file")
            return False
        document.PrinterSettings.PrintToFile, document.PrinterSettings.PrintFileName = True, str(paper)
        return True

    def answer(_: int, text: str) -> bool:
        asked.append(text)
        return True

    windows_editor.choose_printer, windows_editor.ask = to_file, answer

    def walk(state: Any, session: Any) -> None:
        document_views.set_save_picker(lambda ext, *_: str(folder / (stem + ext)))
        document_views.set_image_picker(lambda: str(folder / "test.png"))
        if mode == "more":
            editor_tour.more_files(folder)

        def js(body: str) -> str:
            try:
                return str(state.window.run_js(body))
            except Exception as error:
                return f"error {type(error).__name__}"

        def good(value: str) -> bool:
            return value not in ("", "false", "None") and not value.startswith("error ")

        def devtools(method: str, words: str = "{}") -> str:
            """Asks the browser and waits for its answer, so that a refused request does not pass unseen."""
            from System import Action  # type: ignore[import-not-found]

            asked: list[Any] = []
            state.control.Invoke(Action(lambda: asked.append(
                state.control.CoreWebView2.CallDevToolsProtocolMethodAsync(method, words))))
            end = time.monotonic() + 15
            while not asked[0].IsCompleted and time.monotonic() < end:
                time.sleep(0.05)
            if not asked[0].IsCompleted or asked[0].IsFaulted:
                raise RuntimeError(f"the browser did not do {method}")
            return str(asked[0].Result)

        def tell() -> str:
            devtools("Performance.enable")
            found = {item["name"]: item["value"] for item in json.loads(devtools("Performance.getMetrics"))["metrics"]}
            devtools("Performance.disable")
            return (f"script {found['JSHeapUsedSize'] / 1024 ** 2:.1f} MB, elements {found['Nodes']}, "
                    f"listeners {found['JSEventListeners']}, documents {found['Documents']}")

        def picture(name: str) -> None:
            """The window as it is on the screen, with the frame that Windows draws around it."""
            if "IOAI_PICTURES" not in os.environ:
                return
            import ctypes
            from ctypes import wintypes

            from PIL import ImageGrab

            place, handle = wintypes.RECT(), wintypes.HWND(state.window.native.Handle.ToInt64())
            ctypes.windll.user32.SetForegroundWindow(handle)  # type: ignore[attr-defined,unused-ignore]
            # 9: the frame that is seen, without the invisible border that GetWindowRect counts too.
            ctypes.windll.dwmapi.DwmGetWindowAttribute(  # type: ignore[attr-defined,unused-ignore]
                handle, 9, ctypes.byref(place), ctypes.sizeof(place))
            time.sleep(0.4)
            target = Path(os.environ["IOAI_PICTURES"])
            target.mkdir(parents=True, exist_ok=True)
            ImageGrab.grab((place.left, place.top, place.right, place.bottom)).save(target / f"{name}.png")

        measure.collect, measure.tell = lambda: devtools("HeapProfiler.collectGarbage"), tell
        measure.squeeze = lambda: devtools("Memory.simulatePressureNotification", '{"level":"critical"}')
        try:
            for name, action, wanted in steps:
                if name in editor_tour.SIZES:
                    state.window.resize(*editor_tour.SIZES[name])
                before, value = time.monotonic(), ""
                said = editor_tour.act(js, helpers, action)
                while time.monotonic() - before < seconds and not good(value) and "OVER THE" not in value:
                    value = js(f"{helpers}const r=({wanted}); return typeof r==='string' && r ? r : String(!!r); }})()")
                    time.sleep(0.1)
                print(f"{'PASS' if good(value) else 'FAIL'} {name} {time.monotonic() - before:.1f} s"
                      + ("" if value == "true" else f" {value}" if good(value) else
                         f" (action: {said}; check: {value})"), flush=True)
                if good(value) and mode == "start":
                    measure(name)
                if name == "dashboard" and mode == "start":
                    # Where a slow start spends its time: before the application's own first line, and after it.
                    ran = (time.perf_counter_ns() - state.started_ns) / 1e6
                    begun = (time.time() - psutil.Process().create_time()) * 1000 - ran
                    print(f"stages: Python and imports {begun:.0f} ms, then "
                          + ", ".join(f"{key} {spent:.0f}" for key, spent in state.timings_ms.items())
                          + (f"; read ahead {ahead.done[0] // 1024 ** 2} MB in {ahead.done[1]:.0f} ms" if ahead.done
                             else "; nothing read ahead"), flush=True)
                if (mode == "tour" and name in shared.PICTURES) or not good(value):
                    try:
                        picture(f"{mode}-{name}")
                    except Exception as error:  # a picture never decides whether a step passed
                        print("NOT RUN, picture:", type(error).__name__, error, flush=True)
                if not good(value):
                    failed.append(name)
                    print("   ", js("(()=>'window '+[innerWidth,innerHeight]+' screen '+[screen.width,screen.height]+"
                                    "' status: '+(document.querySelector('.mac-info [role=status]')?.innerText"
                                    " ?? 'none'))()"), flush=True)
                    print("    the page says:", js("(()=>(document.querySelector('main')?.innerText ?? '')"
                                                   ".replace(/\\s+/g,' ').slice(0,900))()"), flush=True)
                if len(failed) > 8:
                    break
            end = time.monotonic() + 60
            while mode in ("live", "more") and document_views.dialog_lock.locked() and time.monotonic() < end:
                time.sleep(0.2)
        except Exception as error:
            failed.append(f"{type(error).__name__}: {error}")
        finally:
            state.window.destroy()

    code, reason = shell.run_desktop(folder / "profile", UI, inspector=walk)
    if mode in ("tour", "live"):
        words = zipfile.ZipFile(saved).read("word/document.xml").decode() if saved.is_file() else ""
        for text in ("Office report", "\u092d", *(("Times New Roman", "<w:tbl>") if mode == "live" else ())):
            if text not in words:
                failed.append(f"the saved document lacks {text}")
    if mode == "more":
        failed += editor_tour.more_missing(folder) + editor_tour.bar_missing(paper)
    if mode == "commands":
        failed += ["not saved: " + name for name in editor_tour.missing(folder)]
    if mode == "live" and not (paper.is_file() and paper.read_bytes().startswith(b"%PDF-")):
        failed.append("nothing was printed")
    for ending, part in ((".xlsx", "xl/workbook.xml"), (".pptx", "ppt/presentation.xml")):
        file = folder / (stem + ending)
        if mode not in ("more", "perf", "start") and (
                not file.is_file() or part not in zipfile.ZipFile(file).namelist()):
            failed.append(f"{file.name} was not written")
    print(f"{mode}: {len(steps)} steps, failed: {failed}, asked before closing: {len(asked)}, window: {code} {reason}")
    return 1 if failed or code else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        from core.local_network import install

        install()
        if "IOAI_PLAIN" in os.environ:
            from ioai_launcher import ahead

            ahead._begun.acquire()  # as if it had been done: this start goes without it
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
        import django

        django.setup()
        sys.exit(check(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]))
    chosen = sys.argv[2] if len(sys.argv) > 2 else "tour"
    if chosen not in ("tour", "live", "commands", "more", "settings", "perf", "start"):
        raise SystemExit(__doc__)
    with tempfile.TemporaryDirectory(dir=Path.home().resolve(), ignore_cleanup_errors=True) as root:
        command = [sys.executable, "-X", "utf8", __file__, "--child", str(Path(sys.argv[1]).resolve(strict=True)),
                   root, chosen]
        if chosen == "start":
            import desktop_resources

            sys.exit(desktop_resources.series(command, dict(os.environ)))
        done = subprocess.run(command, check=False, timeout=480)  # noqa: S603 - this script again
    sys.exit(done.returncode)
