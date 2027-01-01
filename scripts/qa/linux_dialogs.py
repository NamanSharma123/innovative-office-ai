"""The real GTK window with the real file dialogs: pick, work, save. Generated files in a disposable home only.

    xvfb-run -a dbus-run-session -- python scripts/qa/linux_dialogs.py

A timer in the window's own loop fills in each dialog and presses its button, as a person would. The requests are sent
by this script with the session's token, not by clicking in the page.
"""

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("apps/backend", "apps/desktop")]
UI = ROOT / "apps/frontend/dist"


class Person:
    """Answers the dialogs: a list of files to open, a path to save to, or None to cancel."""

    def __init__(self) -> None:
        self.answer: Any = None
        self.titles: list[str] = []
        self.seen: Any = None
        self.ticks = 0

    def tick(self, gtk: Any) -> bool:
        for dialog in gtk.Window.list_toplevels():
            if not isinstance(dialog, gtk.FileChooserDialog) or not dialog.get_visible():
                continue
            if self.seen is not dialog:
                self.seen, self.ticks = dialog, 0
                self.titles.append(dialog.get_filter().get_name() if dialog.get_filter() else "")
                if isinstance(self.answer, list):
                    dialog.set_current_folder(str(self.answer[0].parent))
                elif self.answer is not None:
                    dialog.set_current_folder(str(self.answer.parent))
                    dialog.set_current_name(self.answer.name)
            elif self.answer is None:
                dialog.response(gtk.ResponseType.CANCEL)
            elif isinstance(self.answer, list):
                # The dialog reads its folder in the background, and choosing starts that again: so give it a second.
                self.ticks += 1
                held = set(dialog.get_filenames())
                if {str(path) for path in self.answer} <= held:
                    dialog.response(gtk.ResponseType.OK)
                elif self.ticks > 130:
                    print("gave up on a dialog; it holds", sorted(held), "of several:",
                          dialog.get_select_multiple(), flush=True)
                    dialog.response(gtk.ResponseType.CANCEL)
                elif self.ticks % 7 == 0 and len(self.answer) > 1:
                    dialog.select_all()
                elif self.ticks % 7 == 0:
                    for path in self.answer:
                        if str(path) not in held:
                            dialog.select_filename(str(path))
            elif dialog.get_filename() == str(self.answer):
                dialog.response(gtk.ResponseType.OK)
        return True


def work(session: Any, person: Person, folder: Path, done: list[str]) -> None:
    from docx import Document
    from pypdf import PdfReader, PdfWriter

    def call(path: str, body: Any = None, expected: int = 200) -> Any:
        connection = http.client.HTTPConnection("127.0.0.1", session.port, timeout=60)
        headers = {"Authorization": f"Bearer {session.token}", "Origin": session.origin,
                   "Content-Type": "application/json"}
        connection.request("GET" if body is None else "POST", "/api/v1/" + path,
                           None if body is None else json.dumps(body), headers)
        reply = connection.getresponse()
        found = json.loads(reply.read())
        connection.close()
        if reply.status != expected:
            raise RuntimeError(f"{path}: {reply.status} {found}")
        return found

    def finish(job: str) -> None:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            state = call(f"jobs/{job}/")
            if state["state"] == "succeeded":
                return
            if state["state"] not in ("queued", "running"):
                raise RuntimeError(f"job: {state}")
            time.sleep(0.1)
        raise RuntimeError("the job did not finish")

    if not call("pdf/")["enabled"]:
        raise RuntimeError("PDF is off: the parser sandbox is not verified")
    writer = PdfWriter()
    for width in (300, 310):
        writer.add_blank_page(width, 200)
    source, pages = folder / "दो पेज.PDF", folder / "one page.pdf"
    writer.write(source)
    person.answer = None
    if call("pdf/pick/", {"kind": "pdf"})["selected"] is not False:
        raise RuntimeError("a cancelled dialog picked something")
    person.answer = [source]
    picked = call("pdf/pick/", {"kind": "pdf"})["document"]["id"]
    person.answer = pages
    finish(call("pdf/run/", {"operation": "pages", "documents": [picked], "pages": "2"}, 202)["job_id"])
    if [int(page.mediabox.width) for page in PdfReader(pages).pages] != [310]:
        raise RuntimeError("the saved PDF is wrong")
    done.append("PDF picked, one page saved")

    if call("ocr/")["languages"]:
        person.answer = [folder / "scan.png"]
        picked = call("ocr/pick/", {"kind": "image"})["document"]["id"]
        job = call("ocr/run/", {"document": picked, "language": "eng"}, 202)["job_id"]
        finish(job)
        text = call(f"ocr/result/{job}/")["text"]
        if "office is open" not in text:
            raise RuntimeError("the picture was not read")
        person.answer = folder / "scan.docx"
        call("ocr/save/", {"format": "docx", "text": text})
        if "office is open" not in Document(str(folder / "scan.docx")).paragraphs[0].text:
            raise RuntimeError("the recognised text was not saved")
        done.append("picture picked, read and saved")

    call("vault/create/", {"password": "a long enough password"}, 201)
    both = folder / "both"
    both.mkdir()
    names = [both / "a.txt", both / "b.txt"]
    for name in names:
        name.write_text("private", encoding="utf-8")
    person.answer = names
    if sorted(call("vault/import/", {}, 201)["added"]) != ["a.txt", "b.txt"]:
        raise RuntimeError("two files were not added to the locker")
    done.append("two files added to the locker at once")

    if "en-hi" in call("translate/")["directions"]:
        document = Document()
        document.add_heading("Holiday notice", 1)
        document.add_paragraph("The office will be closed on 26 January.")
        document.save(str(folder / "notice.docx"))
        person.answer = [folder / "notice.docx"]
        job = call("translate/document/", {"direction": "en-hi"}, 202)["job_id"]
        finish(job)
        if "26" not in call(f"translate/result/{job}/")["text"]:
            raise RuntimeError("the document was not translated")
        done.append("document picked and translated")


def make_picture(folder: Path) -> None:
    """Made before the window's process starts: GTK's own font library and Pillow's do not work in one process."""
    from PIL import Image, ImageDraw, ImageFont

    scan = Image.new("L", (1200, 300), 255)
    font = ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 48)
    ImageDraw.Draw(scan).text((60, 110), "The office is open on Monday.", font=font, fill=0)
    scan.save(folder / "scan.png")


def check() -> None:
    from ioai_launcher import linux_window

    folder = Path.home() / "Documents"
    profile = Path.home() / ".ioai-gtk-preview"
    models = os.environ.get("IOAI_TRANSLATION_MODELS")
    if models:
        profile.mkdir(mode=0o700)
        if not linux_window.preview_profile(profile):
            raise SystemExit("the profile was not accepted")
        for direction in ("en-hi", "hi-en"):
            # Not copytree: it would also copy the folder's permissions, and the profile must stay private.
            target = profile / "translation-models" / direction
            target.mkdir(parents=True)
            for file in (Path(models) / direction).iterdir():
                shutil.copyfile(file, target / file.name)
    class Done(list[str]):
        def append(self, line: str) -> None:
            super().append(line)
            print("Real window:", line, flush=True)

    person, done, failed = Person(), Done(), []  # type: ignore[var-annotated]
    factory = linux_window._guarded_view

    def observed(gtk: Any, soup: Any, session: Any, state: Any) -> Any:
        class Checked(factory(gtk, soup, session, state)):  # type: ignore[misc]
            started = False

            def on_load_finish(self, view: Any, status: Any) -> None:
                super().on_load_finish(view, status)
                if state["loaded"] and not self.started:
                    self.started = True
                    gtk.glib.timeout_add(150, person.tick, gtk.gtk)
                    threading.Thread(target=self.flow, daemon=True).start()

            def flow(self) -> None:
                try:
                    work(session, person, folder, done)
                except Exception as error:
                    failed.append(f"{type(error).__name__}: {error}")
                    print("failed:", failed[-1], flush=True)
                finally:
                    gtk.glib.idle_add(self.window.close)

        return Checked

    linux_window._guarded_view = observed
    code, reason = linux_window.run_desktop(profile, UI)
    print("Dialogs seen:", person.titles)
    if failed or code:
        raise SystemExit(f"failed ({code}, {reason}): {failed}")
    for needed in sys.argv[2:]:
        if not any(needed in line for line in done):
            raise SystemExit(f"NOT RUN: {needed}")
    print("Dialogs, services and clean shutdown passed")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        from core.local_network import install

        install()
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
        import django

        django.setup()
        os.umask(0o077)
        check()
    else:
        with tempfile.TemporaryDirectory(dir=Path.home().resolve(), ignore_cleanup_errors=True) as root:
            cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
            documents = Path(root) / "Documents"
            documents.mkdir()
            make_picture(documents)
            env = dict(os.environ, HOME=root, XDG_CACHE_HOME=cache, MESA_SHADER_CACHE_DISABLE="true")
            subprocess.run([sys.executable, __file__, "--child", *sys.argv[1:]], env=env, check=True, timeout=150)  # noqa: S603
