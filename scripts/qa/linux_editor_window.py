"""Every tab of Writer, Sheets and Slides in the real GTK window, with the real engine. Sample text only.

    xvfb-run -a -s "-screen 0 1440x900x24" dbus-run-session -- \\
        python scripts/qa/linux_editor_window.py <folder of fetch_office_engine.py> <folder for pictures> \\
        [tour|live|commands|more|settings|perf|start]

The steps act on the page by script, as the Mac check does; file dialogs are checked by linux_dialogs.py. Ends with 0
only if every step passed.
"""

import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("apps/backend", "apps/desktop", "scripts/qa")]
UI = ROOT / "apps/frontend/dist"
STEP_SECONDS = 20
MODES = ("tour", "live", "commands", "more", "settings", "perf", "start")
PICTURES = ("home-page", "templates-page", "writer-saved", "sheets-home", "slides-design", "dark-writer")


def editing() -> list[tuple[str, str, str]]:
    text = "Office report \u092d\u093e\u0930\u0924"
    return [
        ("writer", "location.hash='#/writer'", "ready()"),
        ("type", f"fill('LibreOffice keyboard input','{text}')", "ready()"),
        ("select", "b('Select all').click()", "ready()"),
        ("bold", "b('Bold').click()", "ready() && b('Bold').getAttribute('aria-pressed')==='true'"),
        ("file", "tab('File').click()", "b('Save as DOCX')"),
        ("writer-saved", "b('Save as DOCX').click()", "title().includes('sample.docx')"),
    ]


def saving() -> list[tuple[str, str, str]]:
    """The other two kinds are saved as well, after the tour."""
    steps = []
    for kind, button, name in (("sheets", "Save as XLSX", "sample.xlsx"), ("slides", "Save as PPTX", "sample.pptx")):
        steps += [
            (f"{kind}-open", f"location.hash='#/{kind}'", "ready() && q('.rb-tabs')"),
            (f"{kind}-file", "tab('File').click()", f"b('{button}')"),
            (f"{kind}-saved", f"b('{button}').click()", f"title().includes('{name}')"),
        ]
    return steps


def printing() -> list[tuple[str, str, str]]:
    return [
        ("print-open", "location.hash='#/writer'", "q('.rb-side[data-module=writer]') && ready() && tab('File')"),
        ("print-file", "tab('File').click()", "b('Print')"),
        ("print", "b('Print').click(); setTimeout(()=>{window.seen=1},3000)",
         "window.seen && ready() && 'status: '+q('.mac-info [role=status]').innerText"),
    ]


def blank_print(paper: Path) -> list[str]:
    """What is wrong with the printed file: it must hold a page that is not empty."""
    import pypdfium2

    if not paper.is_file():
        return ["nothing was printed"]
    document = pypdfium2.PdfDocument(paper.read_bytes())
    try:
        darkest = document[0].render(scale=1).to_pil().convert("L").getextrema()[0]
        return [] if darkest < 100 else ["the printed page is empty"]
    finally:
        document.close()


def check(engine: Path, pictures: Path, mode: str) -> int:
    import desktop_resources
    import editor_tour

    from core import document_views
    from engine import linux_bundle, mac_documents
    from ioai_launcher import linux_print, linux_window

    mac_documents.paths = lambda: linux_bundle.packaged(engine)
    saved = Path.home() / "sample.docx"
    steps = {
        "tour": lambda: editing() + editor_tour.ribbon_tour() + saving(),
        "live": lambda: editor_tour.live_steps() + printing(),
        "commands": editor_tour.command_steps, "settings": editor_tour.settings_steps, "perf": editor_tour.perf_tour,
        "more": editor_tour.more_steps,
        "start": lambda: editor_tour.start_steps("IOAI_LAST" in os.environ),
    }[mode]()
    stem = "starter" if mode == "settings" else "sample"
    step_seconds = 45 if mode == "perf" else STEP_SECONDS
    printed: list[bool] = []
    measure = desktop_resources.Notes()
    if mode == "live":
        from PIL import Image

        Image.new("RGB", (120, 80), "#407be2").save(saved.with_name("test.png"))
    if mode == "more":
        editor_tour.sample_pdf(saved.with_name("in.pdf"))
    failed: list[str] = []
    factory = linux_window._guarded_view

    def observed(gtk: Any, soup: Any, session: Any, state: Any) -> Any:
        class Checked(factory(gtk, soup, session, state)):  # type: ignore[misc]
            started = False

            def on_load_finish(self, view: Any, status: Any) -> None:
                super().on_load_finish(view, status)
                if state["loaded"] and not self.started:
                    self.started = True
                    document_views.set_save_picker(lambda ext, *_: str(saved.with_name(stem + ext)))
                    document_views.set_image_picker(lambda: str(saved.with_name("test.png")))
                    if mode == "more":
                        document_views.set_file_picker(lambda: str(saved.with_name("in.pdf")))
                    threading.Thread(target=self.tour, daemon=True).start()

            def on_main(self, begin: Any) -> Any:
                done, answer = threading.Event(), []

                def finished(view: Any, result: Any, *_: Any) -> None:
                    answer.append((view, result))
                    done.set()

                gtk.glib.idle_add(lambda: begin(finished) and False)
                return answer[0] if done.wait(15) else None

            def js(self, body: str) -> str:
                found = self.on_main(
                    lambda done: self.webview.evaluate_javascript(body, -1, None, None, None, done, None))
                if found is None:
                    return "no answer"
                try:
                    return str(found[0].evaluate_javascript_finish(found[1]).to_string())
                except Exception as error:
                    return f"error {error}"

            def picture(self, name: str) -> None:
                region, options = gtk.webkit.SnapshotRegion.VISIBLE, gtk.webkit.SnapshotOptions.NONE
                found = self.on_main(lambda done: self.webview.get_snapshot(region, options, None, done, None))
                if found is not None:
                    found[0].get_snapshot_finish(found[1]).write_to_png(str(pictures / f"{name}.png"))

            def tour(self) -> None:
                helpers = editor_tour.JS + editor_tour.LIVE
                if mode in ("settings", "start"):
                    helpers += editor_tour.SETTINGS
                try:
                    for name, action, wanted in steps:
                        if name in editor_tour.SIZES:
                            size = editor_tour.SIZES[name]
                            gtk.glib.idle_add(lambda size=size: self.window.resize(*size))
                        before = time.monotonic()
                        said = editor_tour.act(self.js, helpers, action)
                        good = ""
                        while time.monotonic() - before < step_seconds:
                            good = self.js(
                                f"{helpers}const r=({wanted}); "
                                f"return typeof r==='string' && r ? r : String(!!r); }})()")
                            if (good not in ("", "false", "no answer")
                                    and not good.startswith("error ")) or "OVER THE" in good:
                                break
                            time.sleep(0.15)
                        passed = good not in ("", "false", "no answer") and not good.startswith("error ")
                        print(f"{'PASS' if passed else 'FAIL'} {name} {time.monotonic() - before:.1f} s"
                              + ("" if good == "true" else f" {good}" if passed else
                                 f" (action: {said}; check: {good})"), flush=True)
                        if passed and mode == "start":
                            measure(name)
                        if not passed:
                            failed.append(name)
                        if (mode == "tour" and name in PICTURES) or not passed:
                            self.picture(f"{mode}-{name}")
                        if len(failed) > 8:
                            break
                except Exception as error:
                    failed.append(f"{type(error).__name__}: {error}")
                finally:
                    limit = time.monotonic() + 15
                    while (mode in ("live", "more") and time.monotonic() < limit
                           and (not paper.exists() or document_views.dialog_lock.locked())):
                        time.sleep(0.2)  # the dialog opens after the page has its answer
                    gtk.glib.idle_add(self.window.destroy)

        return Checked

    linux_window._guarded_view = observed
    show_dialog, make_job = linux_print.run, linux_print.operation
    paper = saved.with_name("paper.pdf")

    def made(*given: Any) -> Any:
        linux_print.run = lambda gtk, job, parent: watched(gtk, job, parent, given)
        return make_job(*given)

    def watched(gtk: Any, job: Any, parent: Any, given: tuple[Any, ...]) -> None:
        """A person looks at the system's print dialog and cancels it. Then the same pages go to a file."""
        from gi.repository import GLib

        def answer() -> bool:
            for dialog in gtk.Window.list_toplevels():
                if dialog.__gtype__.name == "GtkPrintUnixDialog" and dialog.get_visible():
                    printed.append(True)
                    dialog.response(gtk.ResponseType.CANCEL)
                    return False
            return not paper.exists()

        GLib.timeout_add(300, answer)
        try:
            show_dialog(gtk, job, parent)
            copy = make_job(*given)
            copy.set_export_filename(str(paper))
            copy.run(gtk.PrintOperationAction.EXPORT, parent)
            print("printed to a file:", paper.stat().st_size, "bytes", copy.failed, flush=True)
        except BaseException:
            traceback.print_exc(file=sys.stdout)
            raise

    linux_print.operation = made
    code, reason = linux_window.run_desktop(Path.home() / ".ioai-gtk-preview", UI)
    if mode in ("tour", "live"):
        words = ""
        if saved.is_file():
            with zipfile.ZipFile(saved) as package:
                words = package.read("word/document.xml").decode()
        for text in ("Office report", "\u092d", *(("Times New Roman", "<w:tbl>") if mode == "live" else ())):
            if text not in words:
                failed.append(f"the saved document lacks {text}")
    if mode == "live" and printed != [True]:
        failed.append(f"the print dialog did not open once: {printed}")
    if mode == "live":
        failed += blank_print(paper)
    if mode == "more":
        failed += editor_tour.more_missing(saved.parent) + editor_tour.bar_missing(paper)
    if mode == "commands":
        failed += ["not saved: " + name for name in editor_tour.missing(saved.parent)]
    for ending, part in ((".xlsx", "xl/workbook.xml"), (".pptx", "ppt/presentation.xml")):
        file = saved.with_name(stem + ending)
        if mode not in ("more", "perf", "start") and (
                not file.is_file() or part not in zipfile.ZipFile(file).namelist()):
            failed.append(f"{file.name} was not written")
    from ioai_launcher.linux_window import has_graphics_card

    print("graphics card:", has_graphics_card())
    print(f"{mode}: {len(steps)} steps, failed: {failed}, window: {code} {reason}")
    return 1 if failed or code else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        from core.local_network import install

        install()
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
        import django

        django.setup()
        os.umask(0o077)
        sys.exit(check(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]))
    chosen = sys.argv[3] if len(sys.argv) > 3 else "tour"
    if chosen not in MODES:
        raise SystemExit(__doc__)
    shots = Path(sys.argv[2]).resolve()
    shots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=Path.home().resolve(), ignore_cleanup_errors=True) as root:
        env = dict(os.environ, HOME=root, XDG_CACHE_HOME=str(Path(root) / "cache"))
        command = [sys.executable, __file__, "--child", str(Path(sys.argv[1]).resolve(strict=True)), str(shots), chosen]
        if chosen == "start":
            import desktop_resources

            sys.exit(desktop_resources.series(command, env))
        done = subprocess.run(command, env=env, check=False, timeout=420)  # noqa: S603 - this script again
    sys.exit(done.returncode)
