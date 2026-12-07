"""Text recognition in the REAL desktop window, taking only generated test files. Developer tool; never packaged.

    $env:PYTHONPATH = "apps\\backend;apps\\desktop"
    .venv\\Scripts\\python.exe scripts\\qa\\ocr_dev_mode.py audit <report folder> <language data folder>
    .venv\\Scripts\\python.exe scripts\\qa\\ocr_dev_mode.py product <report folder> <language data folder>
    .venv\\Scripts\\python.exe scripts\\qa\\ocr_dev_mode.py manual <work folder> <language data folder>

The accuracy figures are for generated, typeset pages (clean, and degraded by a script). They say nothing about
photographs or scans of real paper.
"""

import io
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import django

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "apps" / "frontend" / "dist"

SAMPLES = {
    "english": ("eng", [
        "Government of India, Department of Records",
        "Reference number 4821 dated 3 December 2026",
        "The quarterly report is attached for your approval.",
        "Total amount payable is Rs. 1,27,450 only.",
        "Please reply within fifteen working days.",
    ]),
    "hindi": ("hin", [
        "भारत सरकार, अभिलेख विभाग",
        "तिमाही रिपोर्ट आपके अनुमोदन के लिए संलग्न है।",
        "कृपया पंद्रह कार्य दिवसों के भीतर उत्तर दें।",
        "कुल देय राशि केवल एक लाख रुपये है।",
        "यह पत्र सक्षम अधिकारी की अनुमति से जारी किया गया है।",
    ]),
    "mixed": ("hin+eng", [
        "कार्यालय आदेश Office Order number 57",
        "बैठक Monday को सुबह 11 बजे होगी।",
        "सभी अधिकारी report साथ लेकर आएँ।",
        "विषय: वार्षिक बजट Annual Budget 2026",
    ]),
}
TABLE = [
    ("Item", "Quantity", "Price"), ("Paper", "12", "450"), ("Pencil", "30", "90"), ("Folder", "7", "210"),
    ("Staple", "", "35"),
]


def error_rate(expected: str, actual: str) -> float:
    """Character edit distance divided by the length of the expected text. Runs of space count as one space."""
    a, b = " ".join(expected.split()), " ".join(actual.split())
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, start=1):
        current = [i]
        for j, right in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (left != right)))
        previous = current
    return previous[-1] / max(1, len(a))


def build(folder: Path) -> dict[str, Path]:
    import pdf_fixtures
    import pypdfium2
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

    folder.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    pages = []
    for name, (_, lines) in SAMPLES.items():
        typeset = pdf_fixtures.text_to_pdf(folder, name, lines)
        if typeset is None:
            raise RuntimeError("LibreOffice is needed to make the fixtures")
        document = pypdfium2.PdfDocument(typeset.read_bytes())
        page = document[0].render(scale=200 / 72, grayscale=True).to_pil()
        document.close()
        # The text block only, with a margin.
        box = page.point(lambda value: 255 - value).getbbox()
        if box is None:
            raise RuntimeError(f"the typeset page of {name} is empty")
        clean = page.crop((box[0] - 40, box[1] - 40, box[2] + 40, box[3] + 40))
        files[name] = folder / f"{name}.png"
        clean.save(files[name])
        pages.append(clean)
        # Roughly a poor scan: half the resolution, a slight tilt, blur, grey paper and strong JPEG compression.
        poor = clean.resize((clean.width // 2, clean.height // 2), Image.Resampling.BILINEAR)
        poor = poor.rotate(1.5, expand=True, fillcolor=255, resample=Image.Resampling.BICUBIC)
        poor = ImageEnhance.Contrast(poor.filter(ImageFilter.GaussianBlur(0.8))).enhance(0.6)
        files[f"{name}_degraded"] = folder / f"{name}-degraded.jpg"
        poor.save(files[f"{name}_degraded"], "JPEG", quality=35)

    # A scanned document: pictures of pages, with no text inside the PDF.
    files["scan"] = folder / "scan.pdf"
    pages[0].save(files["scan"], "PDF", save_all=True, append_images=[pages[0]], resolution=200)
    files["long_scan"] = folder / "long-scan.pdf"
    pages[0].save(files["long_scan"], "PDF", save_all=True, append_images=[pages[0]] * 29, resolution=200)
    grid = Image.new("L", (1300, 520), 255)
    draw = ImageDraw.Draw(grid)
    font = ImageFont.truetype(str(Path(os.environ["SYSTEMROOT"]) / "Fonts" / "arial.ttf"), 40)
    for row, cells in enumerate(TABLE):
        for column, cell in enumerate(cells):
            draw.text((60 + column * 420, 50 + row * 90), cell, font=font, fill=0)
    files["table"] = folder / "table.png"
    grid.save(files["table"])
    return files


def audit(out: Path, language_data: Path, product: bool = False) -> int:
    """With `product`, nothing is replaced or forced; the language files are put where an installation keeps them."""
    import openpyxl
    import pdf_fixtures
    from desktop_audit import PAGE
    from docx import Document

    from core import document_views
    from ioai_launcher.shell import run_desktop

    work = Path(tempfile.mkdtemp(prefix="ioai-ocr-audit-"))
    files = build(work / "fixtures")
    originals = {path: pdf_fixtures.digest(path.read_bytes()) for path in files.values()}
    if product:
        shutil.copytree(language_data, work / "data" / "language-data")
    else:
        pdf_fixtures.install(files, language_data)
    saved = work / "saved"
    saved.mkdir()
    results: dict[str, dict[str, Any]] = {}
    accuracy: dict[str, dict[str, Any]] = {}
    chosen: list[Path] = []
    destination: list[Path] = []

    def check(name: str, passed: bool, detail: str = "") -> None:
        results[name] = {"passed": bool(passed), "detail": detail[:600]}

    def pick() -> str | None:
        return str(chosen.pop(0)) if chosen else None

    def save(suffix: str) -> str | None:
        return str(destination.pop(0)) if destination else None

    # The panel is found by its own control, because the PDF panel is on the same screen.
    panel = "qa.field('Language of the text').closest('.panel')"

    def script(js: Any, wait: Any) -> None:
        document_views.set_file_picker(pick)
        document_views.set_image_picker(pick)
        document_views.set_save_picker(save)
        js("location.hash = '#/tools'; true")
        wait(lambda: js("!!qa.field('Language of the text')"), "text recognition panel")
        options = js("Array.from(qa.field('Language of the text').options).map((o) => o.value).join(',')")
        check("english_hindi_and_combined_offered", options == "eng,hin,hin+eng", str(options))
        status = f"{panel}.querySelector('[role=status]').textContent"
        box = f"{panel}.querySelector('textarea')"

        def click(label: str) -> None:
            wait(lambda: js(f"(() => {{ const b = Array.from({panel}.querySelectorAll('button'))"
                            f".find((x) => x.textContent.trim() === '{label}'); "
                            "if (!b || b.disabled) return false; b.click(); return true; })()"), f"button {label}")

        def choose(path: Path) -> None:
            chosen.append(path)
            click("Choose a scanned PDF" if path.suffix == ".pdf" else "Choose a picture")
            wait(lambda: js(f"{panel}.querySelector('img')?.alt.includes('{path.name}') && "
                            f"{panel}.querySelector('img').naturalWidth > 0"), f"preview of {path.name}", 60)

        def read(path: Path, language: str, columns: bool = False) -> str:
            js(f"qa.fill('Language of the text', '{language}'); "
               f"(() => {{ const b = {panel}.querySelector('input[type=checkbox]'); "
               f"if (b.checked !== {str(columns).lower()}) b.click(); }})(); true")
            choose(path)
            click("Read text")
            wait(lambda: js(f"!!{box} || {status}.includes('could not')"), f"text of {path.name}", 120)
            return str(js(f"{box}?.value ?? ''"))

        def save_as(label: str, target: Path) -> str:
            destination.append(target)
            click(label)
            return str(wait(lambda: js(f"(() => {{ const t = {status}; return /^Saved|already/.test(t) && t; }})()"),
                            f"{label} message"))

        for name, path in list(files.items()):
            base = name.removesuffix("_degraded")
            if base not in SAMPLES:
                continue
            language, lines = SAMPLES[base]
            started = time.monotonic()
            text = read(path, language)
            rate = error_rate("\n".join(lines), text)
            accuracy[name] = {
                "language": language, "characters": len("\n".join(lines)), "character_error_rate": round(rate, 4),
                "seconds_including_preview": round(time.monotonic() - started, 1), "text": text,
            }
            # A clean typeset page must be readable. Degraded pages are measured, not judged: the check only says that
            # recognition ran, and the figure beside it may be very bad.
            check(f"read_{name}", name.endswith("_degraded") or (bool(text) and rate <= 0.10),
                  f"{'measured only, ' if name.endswith('_degraded') else ''}character error rate {rate:.1%}")

        text = read(files["english"], "eng")
        edited = text + "\nEdited line: जाँच पूरी"
        js(f"(() => {{ const e = {box}; Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')"
           f".set.call(e, {json.dumps(edited)}); e.dispatchEvent(new Event('input', {{ bubbles: true }})); }})(); true")
        # The clipboard itself belongs to the person at this computer, so the audit records what would be written.
        js("window.qaCopied = null; navigator.clipboard.writeText = async (t) => { window.qaCopied = t; }; true")
        click("Copy text")
        wait(lambda: js("window.qaCopied !== null"), "copy")
        check("copy_passes_the_edited_text", js("window.qaCopied") == edited, "clipboard itself not touched")
        target = saved / "letter.docx"
        message = save_as("Save as Word", target)
        found = "\n".join(p.text for p in Document(str(target)).paragraphs) if target.is_file() else ""
        check("photo_to_word", found == edited, message)
        target = saved / "letter.txt"
        message = save_as("Save as text file", target)
        check("save_as_text", target.is_file() and target.read_text(encoding="utf-8-sig") == edited, message)
        before = target.read_bytes()
        message = save_as("Save as text file", target)
        check("existing_file_not_replaced", "already exists" in message and target.read_bytes() == before, message)

        text = read(files["table"], "eng", columns=True)
        target = saved / "table.xlsx"
        message = save_as("Save as Excel", target)
        rows = []
        if target.is_file():
            sheet = openpyxl.load_workbook(target).active
            rows = [tuple(str(cell or "") for cell in row) for row in sheet.iter_rows(values_only=True)]
        check("photo_to_excel_clean_grid", rows == TABLE, f"{rows} {message}")

        text = read(files["scan"], "eng")
        pages = text.count("Government of India")
        check("scanned_pdf_both_pages", pages == 2 and "Read 2 pages" in str(js(status)), str(js(status)))
        click("Next page")
        check("scanned_pdf_page_preview", bool(wait(
            lambda: js(f"{panel}.querySelector('img')?.alt.endsWith('page 2')"), "page 2", 60)))

        choose(files["long_scan"])
        click("Read text")
        progress = wait(lambda: js(f"(() => {{ const m = {status}.match(/(\\d+)%/); return m && Number(m[1]) > 5 "
                                   "&& m[1]; })()"), "progress above 5%", 90)
        check("progress_is_reported", bool(progress), f"{progress}%")
        click("Cancel")
        message = str(wait(lambda: js(f"{status}.startsWith('Cancelled') && {status}"), "cancelled", 60))
        check("cancel_gives_no_text", not js(f"!!{box}"), message)

        stranger = work / "stranger.png"
        stranger.write_bytes(files["table"].read_bytes() + b"x")
        chosen.append(stranger)
        if product:
            choose(stranger)
            check("a_file_that_is_not_a_fixture_is_accepted", True)
        else:
            click("Choose a picture")
            refused = wait(lambda: js("qa.text().includes('only its own test files')"), "refusal", 60)
            check("other_file_refused", bool(refused))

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
            ready = "document.querySelector('.status-badge')?.textContent === 'Local service ready'"
            deadline = time.monotonic() + 60
            while not js(ready) and time.monotonic() < deadline:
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
    (out / "ocr-desktop-audit.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "ocr-accuracy.json").write_text(json.dumps(accuracy, indent=1, ensure_ascii=False), encoding="utf-8")
    for name, image in files.items():
        if name in SAMPLES or name.endswith("_degraded"):
            shutil.copyfile(image, out / image.name)
    for name, result in results.items():
        print(f"{'PASS' if result['passed'] else 'FAIL'} {name}  {result['detail'][:200]}")
    shutil.rmtree(work, ignore_errors=True)
    return 0 if all(result["passed"] for result in results.values()) else 1


def manual(folder: Path, language_data: Path) -> int:
    import pdf_fixtures

    from ioai_launcher.shell import run_desktop

    files = build(folder / "fixtures")
    pdf_fixtures.install(files, language_data)
    print(f"Choose files only from: {folder / 'fixtures'}")
    code, failure = run_desktop(folder / "data", UI)
    if failure:
        print(failure)
    return code


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    django.setup()
    folder, languages = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
    if sys.argv[1] == "manual":
        sys.exit(manual(folder, languages))
    sys.exit(audit(folder, languages, product={"audit": False, "product": True}[sys.argv[1]]))
