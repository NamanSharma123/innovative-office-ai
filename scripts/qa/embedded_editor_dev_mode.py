"""A document edited INSIDE the real application window, with the real restricted LibreOffice (ADR 0009).

    powershell: . .\\scripts\\dev\\storage.ps1
    $env:PYTHONPATH = "apps\\backend;apps\\desktop;tests\\engine;scripts\\qa"; $env:IOAI_INTERACTIVE_TESTS = "1"
    .venv\\Scripts\\python.exe scripts\\qa\\embedded_editor_dev_mode.py <report folder>

Developer tool, never packaged. Network protection is declared verified INSIDE THIS PROCESS only (the product keeps
the gate), and the two operating-system save dialogs are replaced by a script that names generated files. Typing is
real keyboard input into the real editor window. Results are read back with independent libraries. It takes the
keyboard for about a minute. Window-only screenshots, synthetic content.
"""

import ctypes
import json
import os
import re
import shutil
import sys
import time
import zipfile
from ctypes import wintypes
from pathlib import Path
from typing import Any

import django

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
ROOT = Path(__file__).resolve().parents[2]
ENGLISH, HINDI = "Typed inside the application window", "नमस्ते दुनिया"
labels = {"sheets": "New Sheets document", "slides": "New Slides document"}


def main() -> int:
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    django.setup()
    import docx
    import openpyxl
    from desktop_audit import PAGE
    from ui_input import capture_window, focus, press, type_text

    from core import document_views
    from engine import views as engine_views
    from engine.embed import registry
    from engine.embed import views as embed_views
    from engine.embed.windows import Win32Native
    from engine.netguard import NetworkProtection
    from ioai_launcher.shell import run_desktop

    results: dict[str, dict[str, Any]] = {}
    report = out / "report.json"
    docs, data = out / "docs", out / "data"
    shutil.rmtree(docs, ignore_errors=True)  # only this script's own synthetic output folder
    docs.mkdir(exist_ok=True)
    user32 = ctypes.WinDLL("user32")
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    native = Win32Native()
    chosen: list[Path] = []

    def check(name: str, passed: bool, detail: object = "") -> None:
        results[name] = {"passed": bool(passed), "detail": str(detail)[:500]}
        report.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        print(("PASS " if passed else "FAIL ") + name, detail if not passed else "", flush=True)

    def inspect(state: Any, session: Any) -> None:
        window = state.window

        def js(code: str) -> Any:
            return window.run_js(code)

        def wait(probe: Any, what: str, timeout: float = 30.0) -> Any:
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                value = probe()
                if value:
                    return value
                time.sleep(0.05)
            raise TimeoutError(what)

        def editor_state() -> str:
            return str(js("document.querySelector('[data-editor-state]')?.getAttribute('data-editor-state') ?? ''"))

        def session_of() -> Any:
            manager = embed_views.current_manager()
            return None if manager is None else manager._session  # noqa: SLF001 - a developer tool reads it

        def editor_window() -> tuple[int, int] | None:
            current = session_of()
            host = None if current is None else current.host
            adopted = getattr(host, "adopted", None)
            pid = None if current is None else current._editor_pid()  # noqa: SLF001
            return (adopted, pid) if adopted and pid else None

        def visible_editor_windows() -> int:
            """Visible windows of the editor process: exactly one while a document is shown, none while hidden."""
            found = editor_window()
            if found is None:
                return 0
            return sum(
                1 for handle in native.editor_windows(found[1])
                if user32.IsWindowVisible(handle) and native.class_name(handle) == "SALFRAME"
            )

        def area_rect() -> tuple[int, int, int, int]:
            rect = json.loads(js(
                "JSON.stringify((() => { const r = document.querySelector('[data-testid=editor-area]')"
                ".getBoundingClientRect(); return [r.left, r.top, r.width, r.height, innerWidth]; })())"
            ))
            shell = registry.shell_handle() or 0
            ox, oy = native.client_origin(shell)
            scale = native.client_width(shell) / rect[4]
            return (
                ox + round(rect[0] * scale), oy + round(rect[1] * scale), round(rect[2] * scale), round(rect[3] * scale)
            )

        def near(a: tuple[int, int, int, int], b: tuple[int, int, int, int], tolerance: int = 3) -> bool:
            return all(abs(x - y) <= tolerance for x, y in zip(a, b, strict=True))

        def click(label: str, timeout: float = 20.0) -> None:
            wait(lambda: js(f"qa.click({json.dumps(label)})"), f"button {label}", timeout)

        try:
            ready = "document.querySelector('.status-badge')?.textContent === 'Local service ready'"
            wait(lambda: js(ready), "ready", 60)
            service = engine_views.current_service()
            if service is None:
                raise RuntimeError("no engine service")
            service.network_protection = lambda: NetworkProtection("protected")  # type: ignore[method-assign]
            document_views.set_save_picker(lambda _suffix: str(chosen.pop(0)) if chosen else None)
            js("location.reload(); true")
            time.sleep(1.5)
            wait(lambda: js(ready), "reload", 60)
            js(PAGE)
            js("location.hash = '#/writer'; true")
            wait(lambda: js("document.querySelector('h1')?.textContent === 'Writer'"), "Writer screen")

            # 1. New document: one click, no save dialog, no file yet, shown inside the window.
            began = time.monotonic()
            click("New Writer document")
            wait(lambda: editor_state() == "ready", "editor ready", 90)
            elapsed = time.monotonic() - began
            check("new_document_opens_inside_the_window", editor_state() == "ready", f"{elapsed:.2f} s cold")
            check("no_file_created_before_save", not list(docs.iterdir()) and not list(session_of().working.iterdir()))
            found = editor_window()
            if found is None:
                raise RuntimeError("no editor window")
            handle, pid = found
            check("exactly_one_visible_editor_window", visible_editor_windows() == 1)
            time.sleep(0.6)
            check("editor_lies_exactly_over_the_editing_area", near(native.geometry(handle)[:4], area_rect()),
                  f"{native.geometry(handle)[:4]} vs {area_rect()}")
            check("title_is_untitled", "Untitled" in str(js("document.querySelector('.editor-name')?.textContent")))

            # 2. Real typing, toolbar, table.
            pids = {pid}
            check("editor_got_the_keyboard", focus(handle, pids))
            type_text(ENGLISH, pids)
            press("enter", pids=pids)
            type_text(HINDI, pids)
            time.sleep(0.8)
            wait(lambda: js("!!document.querySelector('.editor-dot')"), "unsaved marker", 10)
            check("unsaved_marker_shows", True)
            click("Bold")
            time.sleep(0.4)
            click("Table 3 × 3")
            time.sleep(0.6)
            capture_window(registry.shell_handle() or 0, str(out / "writer-in-window.png"), inside=(handle,))

            # 3. Resize: the editor follows the page.
            window.resize(1000, 720)
            time.sleep(1.2)
            check("editor_follows_a_resize", near(native.geometry(handle)[:4], area_rect()),
                  f"{native.geometry(handle)[:4]} vs {area_rect()}")

            # 4. Page overlays hide the editor and bring it back.
            js("window.dispatchEvent(new KeyboardEvent('keydown', {key: 'k', ctrlKey: true, bubbles: true})); true")
            wait(lambda: js("!!document.querySelector('.palette')"), "palette")
            time.sleep(0.8)
            hidden = visible_editor_windows() == 0
            js("document.querySelector('.palette input').dispatchEvent("
               "new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); true")
            wait(lambda: js("!document.querySelector('.palette')"), "palette closed")
            time.sleep(0.8)
            check("palette_hides_the_editor_and_it_returns", hidden and visible_editor_windows() == 1)

            # 5. Product Save (first time asks where), then a second Save, then a changed destination is protected.
            target = docs / "letter.docx"
            chosen.append(target)
            focus(handle, pids)
            press("ctrl", "s", pids=pids)  # inside the editor: it must arrive at the product's own Save
            wait(lambda: target.is_file(), "saved file from Ctrl+S inside the editor", 60)
            check("ctrl_s_inside_the_editor_uses_the_product_save", not chosen)
            time.sleep(1.0)
            paragraphs = [p.text for p in docx.Document(str(target)).paragraphs]
            check("saved_document_has_the_typed_text", ENGLISH in paragraphs and HINDI in paragraphs, paragraphs)
            check("saved_document_has_the_table", len(docx.Document(str(target)).tables) == 1)
            name_is = "document.querySelector('.editor-name')?.textContent"
            check("title_follows_the_saved_name", wait(lambda: js(name_is) == "letter.docx", "title", 10))
            check("unsaved_marker_cleared", wait(lambda: js("!document.querySelector('.editor-dot')"), "dot", 10))
            focus(handle, pids)
            type_text(" more", pids)
            time.sleep(0.5)
            click("Save")
            wait(lambda: "more" in "".join(docx.Document(str(target)).element.body.itertext()), "second save", 60)
            check("second_save_goes_to_the_same_file_without_a_dialog", not chosen)
            outside = docx.Document(str(target))
            outside.add_paragraph("changed-by-someone-else")
            outside.save(str(target))
            before = target.read_bytes()
            focus(handle, pids)
            type_text(" again", pids)
            time.sleep(0.5)
            click("Save")
            wait(lambda: js("!!document.querySelector('[role=alert]')"), "conflict message", 30)
            alert = str(js("document.querySelector('[role=alert]').textContent"))
            check("a_file_changed_by_someone_else_is_never_overwritten",
                  target.read_bytes() == before and "changed or removed" in alert, alert)

            # 6. Save as: a new file; the changed one stays as the other person left it.
            copy = docs / "letter-2.docx"
            chosen.append(copy)
            focus(handle, pids)
            press("ctrl", "shift", "s", pids=pids)
            wait(lambda: copy.is_file(), "Save as from Ctrl+Shift+S", 60)
            time.sleep(1.0)
            text = "".join(docx.Document(str(copy)).element.body.itertext())
            check("save_as_writes_a_new_file", "again" in text and target.read_bytes() == before, text)
            check("title_follows_save_as", wait(lambda: js(name_is) == "letter-2.docx", "title", 10))
            focus(handle, pids)
            type_text(" last", pids)
            time.sleep(0.5)

            # 7. PDF.
            pdf = docs / "letter.pdf"
            chosen.append(pdf)
            click("Save as PDF")
            wait(lambda: pdf.is_file() and pdf.stat().st_size > 0, "pdf", 90)
            check("pdf_exported", pdf.read_bytes().startswith(b"%PDF"))

            # 7. Closing with unsaved changes asks first, and the editor is hidden while the question is shown.
            click("Close document")
            wait(lambda: js("!!document.querySelector('[role=alertdialog]')"), "confirmation")
            time.sleep(0.8)
            check("confirmation_hides_the_editor", visible_editor_windows() == 0)
            click("Keep editing")
            time.sleep(0.8)
            check("keep_editing_brings_it_back", visible_editor_windows() == 1)
            click("Close document")
            wait(lambda: js("!!document.querySelector('[role=alertdialog]')"), "confirmation again")
            click("Close without saving")
            wait(lambda: js("document.querySelector('[data-editor-state]') === null"), "stage closed", 30)
            import psutil

            wait(lambda: not psutil.pid_exists(pid), "editor process gone", 30)
            check("closing_ends_the_editor_and_its_folder", not psutil.pid_exists(pid) and session_of() is None)

            # 8. A second document can follow, from the editor that was prepared in the background.
            def start(label: str) -> tuple[int, set[int], float]:
                end_wait = time.monotonic() + 25
                while time.monotonic() < end_wait:
                    spare = getattr(embed_views.current_manager(), "_spare", None)
                    if spare is not None and spare.alive() and spare.agent is not None:
                        break
                    time.sleep(0.2)
                time.sleep(4.0)
                began_at = time.monotonic()
                click(label)
                wait(lambda: editor_state() == "ready", label, 90)
                took = time.monotonic() - began_at
                got = editor_window()
                if got is None:
                    raise RuntimeError("no editor window")
                return got[0], {got[1]}, took

            _, _, took = start("New Writer document")
            check("a_second_document_can_be_started", editor_state() == "ready")
            results["warm_click_to_ready_seconds_in_the_app"] = {"passed": True, "detail": f"{took:.2f}"}
            click("Close document")
            wait(lambda: js("document.querySelector('[data-editor-state]') === null"), "closed again", 30)

            # 9. Sheets: cells, a formula that must calculate, Ctrl+S, the file read back.
            js("location.hash = '#/sheets'; true")
            wait(lambda: js("document.querySelector('h1')?.textContent === 'Sheets'"), "Sheets screen")
            handle, pids, _ = start(labels["sheets"])
            check("sheets_opens_inside_the_window", visible_editor_windows() == 1)
            check("sheets_got_the_keyboard", focus(handle, pids))
            for entry in ("12", "30", "=SUM(A1:A2)"):
                type_text(entry, pids)
                time.sleep(0.3)
                press("enter", pids=pids)
                time.sleep(0.3)
            time.sleep(0.8)
            capture_window(registry.shell_handle() or 0, str(out / "sheets-in-window.png"), inside=(handle,))
            book = docs / "totals.xlsx"
            chosen.append(book)
            focus(handle, pids)
            press("ctrl", "s", pids=pids)
            wait(lambda: book.is_file(), "saved workbook", 60)
            time.sleep(1.0)
            formulas = openpyxl.load_workbook(book).active
            values = openpyxl.load_workbook(book, data_only=True).active
            check("sheets_formula_is_saved", formulas["A3"].value == "=SUM(A1:A2)", formulas["A3"].value)
            check("sheets_formula_is_calculated", values["A3"].value == 42, values["A3"].value)
            sheet_pdf = docs / "totals.pdf"
            chosen.append(sheet_pdf)
            click("Save as PDF")
            wait(lambda: sheet_pdf.is_file() and sheet_pdf.stat().st_size > 0, "sheet pdf", 90)
            check("sheets_pdf_exported", sheet_pdf.read_bytes().startswith(b"%PDF"))
            time.sleep(1.5)
            click("Close document")
            wait(lambda: js("document.querySelector('[data-editor-state]') === null"), "sheets closed", 30)
            check("sheets_closes_without_asking_after_save", True)

            # 10. Slides: a presentation, two more slides from the toolbar, Save, the file read back.
            js("location.hash = '#/slides'; true")
            wait(lambda: js("document.querySelector('h1')?.textContent === 'Slides'"), "Slides screen")
            handle, pids, _ = start(labels["slides"])
            check("slides_opens_inside_the_window", visible_editor_windows() == 1)
            click("New slide")
            time.sleep(1.0)
            click("Duplicate")
            time.sleep(1.0)
            capture_window(registry.shell_handle() or 0, str(out / "slides-in-window.png"), inside=(handle,))
            deck = docs / "deck.pptx"
            chosen.append(deck)
            click("Save")
            wait(lambda: deck.is_file(), "saved deck", 60)
            time.sleep(1.0)
            with zipfile.ZipFile(deck) as package:
                slides = [n for n in package.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
            check("slides_new_and_duplicate_are_saved", len(slides) == 3, slides)
            deck_pdf = docs / "deck.pdf"
            chosen.append(deck_pdf)
            click("Save as PDF")
            wait(lambda: deck_pdf.is_file() and deck_pdf.stat().st_size > 0, "deck pdf", 90)
            check("slides_pdf_exported", deck_pdf.read_bytes().startswith(b"%PDF"))
            time.sleep(1.5)
            click("Close document")
            closed_or_asked = (
                "document.querySelector('[data-editor-state]') === null"
                " || !!document.querySelector('[role=alertdialog]')"
            )
            wait(lambda: js(closed_or_asked), "slides close", 30)
            check("slides_closes_without_asking_after_save", js("!document.querySelector('[role=alertdialog]')"))
        except Exception as failure:  # recorded, and the run exits 1
            shown = js("document.querySelector('main')?.innerText") or ""
            check("run_completed", False, f"{type(failure).__name__}: {failure} | {str(shown)[:300]}")
        finally:
            window.destroy()

    code, failure = run_desktop(data, ROOT / "apps" / "frontend" / "dist", inspector=inspect)
    check("window_closed_cleanly", code == 0 and failure is None, f"{code} {failure}")
    return 0 if all(item["passed"] for item in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
