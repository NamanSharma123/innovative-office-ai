"""Document workflows in the REAL desktop window with REAL LibreOffice windows, on generated files only.

    $env:PYTHONPATH = "apps\\backend;apps\\desktop"
    .venv\\Scripts\\python.exe scripts\\qa\\documents_dev_mode.py <report folder>

Developer tool, never packaged. Opening is switched on and network protection is declared verified INSIDE THIS PROCESS
only; the product keeps both gates. The operating system dialogs are replaced by a script that names the generated
files, and `uno_drive.py` types, saves and closes in the LibreOffice window in place of a person. Everything else is
the application. Outputs are read back here with independent libraries. The window is opened twice (restart).
"""

import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import django

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
ROOT = Path(__file__).resolve().parents[2]
DRIVER = Path(__file__).with_name("uno_drive.py")
TYPES = (("writer", "Writer", ".docx"), ("sheets", "Sheets", ".xlsx"), ("slides", "Slides", ".pptx"))
AUTOSAVE_WAIT = 100.0


def text_of(path: Path) -> str:
    """Independent of LibreOffice."""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        import docx

        return "\n".join(paragraph.text for paragraph in docx.Document(str(path)).paragraphs)
    if suffix == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True)
        try:
            return "\n".join(str(cell) for sheet in book for row in sheet.values for cell in row if cell is not None)
        finally:
            book.close()
    import zipfile

    with zipfile.ZipFile(path) as package:
        wanted = ("ppt/slides/", "content.xml")
        return "\n".join(
            package.read(name).decode("utf-8", "replace") for name in package.namelist() if name.startswith(wanted)
        )


def editors(pipe: str) -> list[Any]:
    import psutil

    return [
        process for process in psutil.process_iter(["cmdline"])
        if any(pipe in part for part in process.info["cmdline"] or [])
    ]


def wait_gone(pipe: str) -> None:
    deadline = time.monotonic() + 60
    while editors(pipe):
        if time.monotonic() > deadline:
            raise TimeoutError("the editor did not close")
        time.sleep(0.3)


def run_window(number: int, work: Path, report: Path) -> None:
    django.setup()
    from desktop_audit import PAGE

    from core import document_views
    from engine import editor, macro_source
    from engine import views as engine_views
    from engine.detect import detect
    from engine.netguard import NetworkProtection
    from ioai_launcher.shell import run_desktop

    engine = detect()
    docs, data = work / "docs", work / "data"
    docs.mkdir(exist_ok=True)
    pipes: list[str] = []
    original_command = editor.editor_command

    def with_pipe(*args: Any, **kwargs: Any) -> list[str]:
        command = original_command(*args, **kwargs)
        pipes.append("ioai-dev-" + secrets.token_hex(16))
        return [*command[:-1], f"--accept=pipe,name={pipes[-1]};urp;", command[-1]]

    editor.editor_command = with_pipe
    results: dict[str, dict[str, Any]] = {}
    chosen: list[Path] = []
    destination: list[Path] = []

    def check(name: str, passed: bool, detail: str = "") -> None:
        results[name] = {"passed": bool(passed), "detail": str(detail)[:600]}
        report.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")

    def drive(action: str, name: str, text: str | None = None, *, close: bool = True) -> None:
        pipe = pipes[-1]
        reply = subprocess.run(  # noqa: S603 - the detected LibreOffice Python and this repository's script
            [str(engine.python), "-s", "-P", "-B", str(DRIVER)],
            input=json.dumps({"pipe": pipe, "action": action, "name": name, "text": text}) + "\n",
            capture_output=True, text=True, timeout=150, check=False,
        )
        if reply.returncode != 0:
            raise RuntimeError(f"driver: {reply.stderr[-300:]}")
        if close:
            wait_gone(pipe)

    def script(js: Any, wait: Any, go: Any) -> None:
        service = engine_views.current_service()
        if service is None:
            raise RuntimeError("no engine service")
        service.opening_enabled = True
        service.network_protection = lambda: NetworkProtection("protected")  # type: ignore[method-assign]
        document_views.set_file_picker(lambda: str(chosen.pop(0)) if chosen else None)
        document_views.set_save_picker(lambda _: str(destination.pop(0)) if destination else None)
        # The page read the engine state before the lines above: read it again.
        js("location.reload(); true")
        time.sleep(1.5)
        wait(lambda: js("document.querySelector('.status-badge')?.textContent === 'Local service ready'"), "reload", 60)
        js(PAGE)

        def click(label: str, timeout: float = 40.0) -> None:
            wait(lambda: js(f"qa.click({json.dumps(label)})"), f"button {label}", timeout)

        def says(text: str, timeout: float = 90.0) -> None:
            wait(lambda: js(f"qa.text().includes({json.dumps(text)})"), f"text {text}", timeout)

        def recent() -> None:
            go("home", "Home")
            go("recent", "Recent")

        def in_progress() -> None:
            go("home", "Home")
            go("recovery", "Recovery")

        if number == 1:
            for kind, label, suffix in TYPES:
                target = docs / f"{kind}{suffix}"
                destination.append(target)
                go("home", "Home")
                count = len(pipes)
                click(f"New {label} document")
                says("Document saved. LibreOffice is opening it", 200)
                check(f"{kind}_one_editor_started", len(pipes) == count + 1)
                drive("save_close", target.name, f"typed-in-{kind}")
                check(f"{kind}_create_edit_save", f"typed-in-{kind}" in text_of(target), target.name)

            original = docs / "writer.docx"
            recent()
            click("Open writer.docx")
            says("private working copy")
            before = original.read_bytes()
            drive("save_close", original.name, "second-edit")
            check("editing_the_copy_leaves_the_original", original.read_bytes() == before)
            in_progress()
            click("Save changes to the original of writer.docx")
            says("Saved to the original file")
            check("save_back_after_close", "second-edit" in text_of(original))

            click("Open writer.docx again")
            says("LibreOffice is opening the working copy")
            drive("save_close", original.name, "third-edit")
            import docx

            outside = docx.Document(str(original))
            outside.add_paragraph("changed-by-someone-else")
            outside.save(str(original))
            in_progress()
            says("Someone else changed the original file, and this copy has changes too.")
            check("conflict_is_detected", True)
            copy = docs / "saved-as.docx"
            destination.append(copy)
            click("Save a copy of writer.docx under a new name")
            says("Saved under the new name")
            check("save_as", "third-edit" in text_of(copy) and "changed-by-someone-else" in text_of(original))
            click("Replace their version…")
            click("Replace their version")
            says("Their version was kept as a backup")
            backups = list((data / "workcopies").glob("*/backups/*modified-*"))
            check("replace_keeps_their_version",
                  "third-edit" in text_of(original) and len(backups) == 1
                  and "changed-by-someone-else" in text_of(backups[0]), f"{len(backups)} backups")

            # Left unsaved on purpose: it must still be there after the restart.
            recent()
            click("Open sheets.xlsx")
            says("private working copy")
            drive("save_close", "sheets.xlsx", "kept-over-restart")

            # Typed and never saved, then the editor is killed.
            recent()
            click("Open slides.pptx")
            says("private working copy")
            drive("leave", "slides.pptx", "unsaved-before-crash", close=False)
            time.sleep(AUTOSAVE_WAIT)
            pipe = pipes[-1]
            for process in editors(pipe):
                process.kill()
            wait_gone(pipe)
            check("editor_killed_with_unsaved_text", True)
        else:
            in_progress()
            says("sheets.xlsx")
            click("Open sheets.xlsx again")
            says("LibreOffice is opening the working copy")
            drive("save_close", "sheets.xlsx")
            in_progress()
            click("Save changes to the original of sheets.xlsx")
            says("Saved to the original file")
            check("work_survives_restart_and_saves", "kept-over-restart" in text_of(docs / "sheets.xlsx"))

            says("Recovered work")
            time.sleep(1)
            found = js("!!qa.all('button').find((b) => (b.getAttribute('aria-label') || '')"
                       ".startsWith('Save a copy of recovered'))")
            if found:
                name = js("qa.all('button').map((b) => b.getAttribute('aria-label') || '')"
                          ".find((l) => l.startsWith('Save a copy of recovered')).slice(25)")
                restored = docs / ("recovered" + Path(name).suffix)
                destination.append(restored)
                click(f"Save a copy of recovered {name}")
                says("The recovered data is still kept")
                check("crash_recovery_restores_unsaved_text", "unsaved-before-crash" in text_of(restored), name)
            else:
                left = [str(p.relative_to(data)) for p in data.glob("editor-profiles*/*/user/backup/*")]
                check("crash_recovery_restores_unsaved_text", False, f"no recovery file listed; found {left}")

            # Macro text: a LibreOffice-written document, edited as text, saved as a new file.
            source = docs / "real.odt"
            chosen.append(source)
            go("home", "Home")
            click("Open a file")
            says("private working copy")
            drive("save_close", source.name)
            go("macros", "Macro Manager")
            click("Show the macros in real.odt")
            click("New module")
            js("qa.fill('Module name', 'Greeting'); true")
            text = "Sub Greeting\n  ' नमस्ते\nEnd Sub\n"
            js(f"qa.fill('Basic source', {json.dumps(text)}); true")
            click("Save module")
            says("the original is not replaced")
            saved = docs / "with-macro.odt"
            destination.append(saved)
            in_progress()
            click("Save a copy of real.odt under a new name")
            says("Saved under the new name")
            check("macro_created_and_saved_as",
                  macro_source.read_module(saved, "Standard", "Greeting") == text
                  and macro_source.list_modules(source) == [])

    error: list[str] = []

    def inspect(state: Any, session: Any) -> None:
        window = state.window

        def js(code: str) -> Any:
            return window.run_js(code)

        def wait(probe: Any, what: str, timeout: float = 25.0) -> Any:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                value = probe()
                if value:
                    return value
                time.sleep(0.1)
            raise TimeoutError(what)

        def go(route: str, title: str) -> None:
            js(f"location.hash = '#/{route}'; true")
            wait(lambda: js(f"document.querySelector('h1')?.textContent === '{title}'"), f"{title} screen")

        try:
            wait(lambda: js("document.querySelector('.status-badge')?.textContent === 'Local service ready'"),
                 "ready", 60)
            script(js, wait, go)
        except Exception as failure:  # recorded, and the run exits 1
            shown = js("document.querySelector('main')?.innerText") or ""
            error.append(f"{type(failure).__name__}: {failure} | screen: {shown[:400]}")
        finally:
            for pipe in pipes:
                for process in editors(pipe):
                    process.kill()
            window.destroy()

    code, startup_failure = run_desktop(data, ROOT / "apps" / "frontend" / "dist", inspector=inspect)
    check(f"window_{number}_closed_cleanly", code == 0 and startup_failure is None, f"{code} {startup_failure}")
    if error:
        check(f"session_{number}_completed", False, error[0])


def make_odt(work: Path) -> None:
    """One LibreOffice-written ODT, made by a headless engine on a new hardened profile."""
    import threading

    sys.path.insert(0, str(ROOT / "apps" / "backend"))
    from core.private_dirs import ensure_private_directory
    from engine.adapter import ENGINE_MEMORY_LIMIT, ENGINE_PROCESS_LIMIT
    from engine.detect import detect
    from engine.profile import write_hardened_profile
    from jobs.process_runner import clean_environment, run_worker

    engine = detect()
    folder = ensure_private_directory(work / "odt")
    request = {
        "action": "make_odf_documents", "soffice": str(engine.soffice),
        "profile_url": write_hardened_profile(folder / "profile").as_uri(),
        "pipe": "ioai-dev-" + secrets.token_hex(16), "folder": str(folder), "text": "synthetic document",
    }
    run_worker(
        [str(engine.python), "-s", "-P", "-B", str(ROOT / "tests" / "engine" / "uno_fixture.py")],
        clean_environment(folder), folder, {"params": request}, ENGINE_MEMORY_LIMIT, ENGINE_PROCESS_LIMIT,
        threading.Event(), time.monotonic() + 150, lambda _: None,
    )
    (work / "docs").mkdir(exist_ok=True)
    shutil.copy2(folder / "real.odt", work / "docs" / "real.odt")


def main() -> int:
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="ioai-documents-"))
    make_odt(work)
    results: dict[str, dict[str, Any]] = {}
    for number in (1, 2):
        report = work / f"window-{number}.json"
        command = [sys.executable, __file__, "--window", str(number), str(work), str(report)]
        try:
            subprocess.run(command, timeout=900, check=False)  # noqa: S603 - this script with its own arguments
        except subprocess.TimeoutExpired:
            results[f"session_{number}_completed"] = {"passed": False, "detail": "no result within 900 s"}
        if report.is_file():
            results.update(json.loads(report.read_text(encoding="utf-8")))
        if any(name.startswith("session_") for name in results):
            break
    (out / "documents.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    for name, result in results.items():
        print(f"{'PASS' if result['passed'] else 'NO  '} {name}")
        if not result["passed"]:
            print("     ", result["detail"].replace("\n", " "))
    shutil.rmtree(work, ignore_errors=True)
    return 0 if all(result["passed"] for result in results.values()) else 1


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1] == "--window":
        run_window(int(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    else:
        sys.exit(main())
