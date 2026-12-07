"""PDF tools in the REAL desktop window, taking only generated test files. Developer tool; never packaged.

    $env:PYTHONPATH = "apps\\backend;apps\\desktop"
    .venv\\Scripts\\python.exe scripts\\qa\\pdf_dev_mode.py manual <folder>   # you click; choose files from the folder
    .venv\\Scripts\\python.exe scripts\\qa\\pdf_dev_mode.py audit <report folder>   # runs every operation by itself
    .venv\\Scripts\\python.exe scripts\\qa\\pdf_dev_mode.py product <report folder>  # the same, nothing forced

In the audit the two operating system dialogs are replaced by a script that names the files; everything else (window,
page, API, jobs, worker processes) is the application. Outputs are read back here, not trusted from the screen.
"""

import io
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

import django

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "apps" / "frontend" / "dist"


def audit(out: Path, product: bool = False) -> int:
    """With `product`, nothing is replaced or forced: the application's own gate and protected area take the files."""
    import pdf_fixtures
    import pypdf
    import pypdfium2
    from desktop_audit import PAGE
    from PIL import Image

    from core import document_views
    from ioai_launcher.shell import run_desktop

    work = Path(tempfile.mkdtemp(prefix="ioai-pdf-audit-"))
    files = pdf_fixtures.build(work / "fixtures")
    stranger = pdf_fixtures.text_pdf(work / "stranger.pdf", [200], "Not a fixture")
    originals = {path: pdf_fixtures.digest(path.read_bytes()) for path in files.values()}
    if not product:
        pdf_fixtures.install(files)
    saved = work / "saved"
    saved.mkdir()
    results: dict[str, dict[str, Any]] = {}
    chosen: list[Path] = []
    destination: list[Path] = []

    def check(name: str, passed: bool, detail: str = "") -> None:
        results[name] = {"passed": bool(passed), "detail": detail[:600]}

    def pick() -> str | None:
        return str(chosen.pop(0)) if chosen else None

    def save(suffix: str) -> str | None:
        return str(destination.pop(0)) if destination else None

    def widths(path: Path) -> list[int]:
        return [round(float(page.mediabox.width)) for page in pypdf.PdfReader(path).pages]

    def script(js: Any, wait: Any) -> None:
        document_views.set_file_picker(pick)
        document_views.set_image_picker(pick)
        document_views.set_save_picker(save)
        js("location.hash = '#/pdf'; true")
        wait(lambda: js("!!document.querySelector('input[name=pdf-task]')"), "PDF workbench")
        labelled = js("qa.text().includes('Development test mode')")
        check("product_mode_has_no_test_label" if product else "test_mode_is_labelled", labelled != product)
        status = "document.querySelector('main [role=status]').textContent"

        def start(task: str, inputs: list[Path], add: str) -> None:
            js("qa.all('button[aria-label^=\"Remove \"]').forEach((b) => b.click()); true")
            choose = "document.querySelector('input[name=pdf-task][value={}]').click(); true"
            js(choose.format("compress"))
            js(choose.format(task))
            js("qa.all('button[aria-label^=\"Remove \"]').forEach((b) => b.click()); true")
            wait(lambda: js("qa.all('button[aria-label^=\"Remove \"]').length === 0"), "empty list")
            for number, path in enumerate(inputs, start=1):
                chosen.append(path)
                wait(lambda: js(f"qa.click('{add}')"), f"button {add}")
                if len(inputs) > 1:
                    count = "qa.all('button[aria-label^=\"Remove \"]').length"
                    wait(lambda number=number, count=count: js(f"{count} === {number}"), "file listed")
                else:
                    wait(lambda path=path: js(f"qa.text().includes('{path.name}')"), "file listed")

        def run(action: str, target: Path) -> str:
            destination.append(target)
            wait(lambda: js(f"qa.click('{action}')"), f"button {action}")
            finished = f"(() => {{ const t = {status}; return t && !t.startsWith('Working') && t; }})()"
            return str(wait(lambda: js(finished), f"result of {action}", 120))

        # Viewing: properties, first page, then the next page.
        start("pages", [files["report"]], "Choose a PDF file")
        image = "document.querySelector('img[alt^=\"Page \"]')"
        wait(lambda: js(f"{image}?.naturalWidth > 0"), "page 1 preview", 60)
        # The details are a second job and can arrive after the picture.
        wait(lambda: js("qa.text().includes('Synthetic Report')"), "document details", 60)
        text = js("qa.text()")
        shown = text[max(0, text.find("report.pdf") - 100):]
        check("view_properties_and_page_1", "4 pages" in text and "Synthetic Report" in text, shown[:600])
        first = js(f"{image}.src")
        js("qa.click('Next page'); true")
        wait(lambda: js(f"{image}?.alt.startsWith('Page 2 ') && {image}.naturalWidth > 0"), "page 2 preview", 60)
        check("view_page_2", js(f"{image}.src") != first)

        target = saved / "merged.pdf"
        start("merge", [files["report"], files["annex"]], "Add a PDF file")
        js("qa.click('Move annex.pdf up'); true")
        message = run("Merge", target)
        check("merge", target.is_file() and widths(target) == [300, 310, 200, 210, 220, 230], message)

        target = saved / "pages.pdf"
        start("pages", [files["report"]], "Choose a PDF file")
        js("qa.fill('Pages', '4, 1-2'); true")
        message = run("Save pages", target)
        check("extract_and_reorder", target.is_file() and widths(target) == [230, 200, 210], message)

        target = saved / "rotated.pdf"
        start("rotate", [files["report"]], "Choose a PDF file")
        js("qa.fill('Pages', '2'); qa.fill('Turn clockwise', '90'); true")
        message = run("Rotate", target)
        turns = [page.rotation for page in pypdf.PdfReader(target).pages] if target.is_file() else []
        check("rotate", turns == [0, 90, 0, 0], f"{turns} {message}")

        target = saved / "parts.zip"
        start("split", [files["report"]], "Choose a PDF file")
        js("qa.fill('Pages in each part', '3'); true")
        message = run("Split", target)
        parts = []
        if target.is_file():
            with zipfile.ZipFile(target) as archive:
                parts = [len(pypdf.PdfReader(io.BytesIO(archive.read(n))).pages) for n in sorted(archive.namelist())]
        check("split", parts == [3, 1], f"{parts} {message}")

        target = saved / "pictures.zip"
        start("images", [files["photos"]], "Choose a PDF file")
        message = run("Extract pictures", target)
        sizes = []
        if target.is_file():
            with zipfile.ZipFile(target) as archive:
                sizes = [Image.open(io.BytesIO(archive.read(n))).size for n in archive.namelist()]
        check("extract_pictures", sizes == [(600, 400), (600, 400)], f"{sizes} {message}")

        target = saved / "report.txt"
        start("text", [files["report"]], "Choose a PDF file")
        message = run("Extract text", target)
        found = target.read_text(encoding="utf-8-sig") if target.is_file() else ""
        check("extract_text", all(f"Report page {n}" in found for n in range(1, 5)), message)

        if "hindi" in files:
            target = saved / "hindi.txt"
            start("text", [files["hindi"]], "Choose a PDF file")
            message = run("Extract text", target)
            found = " ".join(target.read_text(encoding="utf-8-sig").split()) if target.is_file() else ""
            (out / "hindi-extracted.txt").write_text(found, encoding="utf-8")
            exact = [line for line in pdf_fixtures.HINDI_LINES if line in found]
            check("extract_hindi_text_exact", len(exact) == len(pdf_fixtures.HINDI_LINES),
                  f"{len(exact)} of {len(pdf_fixtures.HINDI_LINES)} lines exact. Extracted: {found}")
        else:
            check("extract_hindi_text_exact", False, "NOT RUN: no LibreOffice to make the fixture")

        target = saved / "from-pictures.pdf"
        start("from_images", [files["png"], files["jpg"]], "Add a picture")
        message = run("Make PDF", target)
        pages = len(pypdfium2.PdfDocument(target.read_bytes())) if target.is_file() else 0
        check("pictures_to_pdf", pages == 2, message)

        for label, source, reduce in (("lossless", "report", False), ("reduced_quality", "photos", True)):
            target = saved / f"small-{label}.pdf"
            start("compress", [files[source]], "Choose a PDF file")
            js(f"(() => {{ const b = document.querySelector('input[type=checkbox]'); "
               f"if (b.checked !== {str(reduce).lower()}) b.click(); }})(); true")
            message = run("Compress", target)
            after = target.stat().st_size if target.is_file() else 0
            before = files[source].stat().st_size
            check(f"compress_{label}", 0 < after < before and len(widths(target)) == len(widths(files[source])),
                  f"{before} -> {after} bytes. {message}")

        target = saved / "cancelled.zip"
        start("split", [files["big"]], "Choose a PDF file")
        js("qa.fill('Pages in each part', '1'); true")
        destination.append(target)
        wait(lambda: js("qa.click('Split')"), "button Split")
        wait(lambda: js("qa.click('Cancel')"), "cancel button", 30)
        message = str(wait(lambda: js(f"{status}.startsWith('Cancelled') && {status}"), "cancelled", 60))
        check("cancel_leaves_no_output", not target.exists(), message)

        for name, source, words in (
            ("damaged_file_message", files["damaged"], "damaged"),
            ("password_file_message", files["locked"], "password protected"),
            *([] if product else [("other_file_refused", stranger, "only its own test files")]),
        ):
            target = saved / f"{name}.txt"
            start("text", [source], "Choose a PDF file")
            message = run("Extract text", target)
            check(name, words in message and not target.exists(), message)

        if product:
            target = saved / "own-file.txt"
            start("text", [stranger], "Choose a PDF file")
            message = run("Extract text", target)
            check("a_file_that_is_not_a_fixture_is_processed",
                  target.is_file() and "Not a fixture" in target.read_text(encoding="utf-8-sig"), message)

        existing = saved / "report.txt"
        before_bytes = existing.read_bytes()
        start("text", [files["annex"]], "Choose a PDF file")
        message = run("Extract text", existing)
        check("existing_file_not_replaced", existing.read_bytes() == before_bytes and "already exists" in message,
              message)

    error: list[str] = []

    def inspect(state: Any, session: Any) -> None:
        def js(code: str) -> Any:
            return state.window.run_js(code)

        def wait(probe: Any, what: str, timeout: float = 25.0) -> Any:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                value = probe()
                if value:
                    return value
                time.sleep(0.05)
            raise TimeoutError(f"{what}: {js('qa.text()')[-300:]}")

        try:
            wait_ready = "document.querySelector('.status-badge')?.textContent === 'Local service ready'"
            deadline = time.monotonic() + 60
            while not js(wait_ready) and time.monotonic() < deadline:
                time.sleep(0.1)
            js(PAGE)
            script(js, wait)
        except Exception as failure:  # recorded, and the audit exits 1
            error.append(f"{type(failure).__name__}: {failure}".replace(session.token, "[token]"))
        finally:
            state.window.destroy()

    out.mkdir(parents=True, exist_ok=True)
    code, startup_failure = run_desktop(work / "data", UI, inspector=inspect)
    check("window_closed_cleanly", code == 0 and startup_failure is None, f"{code} {startup_failure}")
    if error:
        check("session_completed", False, error[0])
    check("originals_unchanged", all(pdf_fixtures.digest(p.read_bytes()) == d for p, d in originals.items()))
    leftovers = [p.name for p in (work / "data" / "tmp").glob("*") if p.is_dir()]
    check("no_working_folders_left", not leftovers, ", ".join(leftovers))
    (out / "pdf-desktop-audit.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    for name, result in results.items():
        print(f"{'PASS' if result['passed'] else 'FAIL'} {name}  {result['detail'][:200]}")
    shutil.rmtree(work, ignore_errors=True)
    return 0 if all(result["passed"] for result in results.values()) else 1


def manual(folder: Path) -> int:
    import pdf_fixtures

    from ioai_launcher.shell import run_desktop

    files = pdf_fixtures.build(folder / "fixtures")
    pdf_fixtures.install(files)
    print(f"Choose files only from: {folder / 'fixtures'}")
    code, failure = run_desktop(folder / "data", UI)
    if failure:
        print(failure)
    return code


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    django.setup()
    folder = Path(sys.argv[2]).resolve()
    if sys.argv[1] == "manual":
        sys.exit(manual(folder))
    sys.exit(audit(folder, product={"audit": False, "product": True}[sys.argv[1]]))
