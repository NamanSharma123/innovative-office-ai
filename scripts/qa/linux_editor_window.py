"""Every tab of Writer, Sheets and Slides in the real GTK window, with the real engine. Sample text only.

    xvfb-run -a -s "-screen 0 1440x900x24" dbus-run-session -- \\
        python scripts/qa/linux_editor_window.py <folder of fetch_office_engine.py> <folder for pictures>

The steps act on the page by script, as the Mac check does; file dialogs are checked by linux_dialogs.py. Ends with 0
only if every step passed.
"""

import os
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("apps/backend", "apps/desktop", "scripts/qa")]
UI = ROOT / "apps/frontend/dist"
STEP_SECONDS = 20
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


def check(engine: Path, pictures: Path) -> int:
    import editor_tour

    from core import document_views
    from engine import linux_bundle, mac_documents
    from ioai_launcher import linux_window

    mac_documents.paths = lambda: linux_bundle.packaged(engine)
    saved = Path.home() / "sample.docx"
    steps = editing() + editor_tour.ribbon_tour() + saving()
    failed: list[str] = []
    factory = linux_window._guarded_view

    def observed(gtk: Any, soup: Any, session: Any, state: Any) -> Any:
        class Checked(factory(gtk, soup, session, state)):  # type: ignore[misc]
            started = False

            def on_load_finish(self, view: Any, status: Any) -> None:
                super().on_load_finish(view, status)
                if state["loaded"] and not self.started:
                    self.started = True
                    document_views.set_save_picker(lambda ext, *_: str(saved.with_suffix(ext)))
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
                try:
                    for name, action, wanted in steps:
                        before = time.monotonic()
                        said = self.js(f"{helpers}{action}; return 'done'; }})()")
                        good = ""
                        while time.monotonic() - before < STEP_SECONDS:
                            good = self.js(f"{helpers}return String(!!({wanted})); }})()")
                            if good == "true":
                                break
                            time.sleep(0.15)
                        passed = good == "true"
                        print(f"{'PASS' if passed else 'FAIL'} {name} {time.monotonic() - before:.1f} s"
                              + ("" if passed else f" (action: {said}; check: {good})"), flush=True)
                        if not passed:
                            failed.append(name)
                        if name in PICTURES or not passed:
                            self.picture(name)
                        if len(failed) > 8:
                            break
                except Exception as error:
                    failed.append(f"{type(error).__name__}: {error}")
                finally:
                    gtk.glib.idle_add(self.window.destroy)

        return Checked

    linux_window._guarded_view = observed
    code, reason = linux_window.run_desktop(Path.home() / ".ioai-gtk-preview", UI)
    words = ""
    if saved.is_file():
        with zipfile.ZipFile(saved) as package:
            words = package.read("word/document.xml").decode()
    if "Office report" not in words or "\u092d" not in words:
        failed.append("the saved document does not hold the text")
    for name, part in (("sample.xlsx", "xl/workbook.xml"), ("sample.pptx", "ppt/presentation.xml")):
        file = saved.with_name(name)
        if not file.is_file() or part not in zipfile.ZipFile(file).namelist():
            failed.append(f"{name} was not written")
    print(f"{len(steps)} steps, failed: {failed}, window: {code} {reason}")
    return 1 if failed or code else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        from core.local_network import install

        install()
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
        import django

        django.setup()
        os.umask(0o077)
        sys.exit(check(Path(sys.argv[2]), Path(sys.argv[3])))
    shots = Path(sys.argv[2]).resolve()
    shots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=Path.home().resolve(), ignore_cleanup_errors=True) as root:
        env = dict(os.environ, HOME=root, XDG_CACHE_HOME=str(Path(root) / "cache"))
        done = subprocess.run(  # noqa: S603 - this script again
            [sys.executable, __file__, "--child", str(Path(sys.argv[1]).resolve(strict=True)), str(shots)],
            env=env, check=False, timeout=420)
    sys.exit(done.returncode)
