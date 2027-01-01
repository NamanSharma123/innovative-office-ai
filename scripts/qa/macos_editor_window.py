"""Synthetic editor interactions in the real Cocoa shell with a temporary data directory."""
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import AppKit
import editor_tour
from PyObjCTools import AppHelper
from webview.platforms import cocoa

from engine import mac_documents
from engine.mac_bundle import bundle_paths
from ioai_launcher import __main__ as launcher
from ioai_launcher import macos

JS = editor_tour.JS
STEPS = [
    ("open", "location.hash='#/writer'", "b('Draft editor')"),
    ("draft", "b('Draft editor').click()", "q('textarea')"),
    ("writer", r"fill('Document text','Quarterly review\n\nहिन्दी परीक्षण\n\nProject update for December.')",
     "q('textarea').value.includes('हिन्दी')"),
    ("heading", "b('First line as heading').click()", "q('[data-format=heading]')"),
    ("preview", "b('LibreOffice preview').click()", "q('.mac-preview img')?.naturalWidth===960"),
    ("edit", "b('Back to editing').click()", "!q('.mac-preview')"),
    ("side", "b('Live preview').click()", "q('.mac-live')"),
    ("live", "fill('Heading','Quarterly report')", "q('.mac-live img')?.naturalWidth===960"),
    ("grid", "location.hash='#/sheets'", "b('Draft editor')"),
    ("draft-grid", "b('Draft editor').click()", "q('.mac-cells')"),
    ("first", "fill('A1','10')", "q('[aria-label=A1]').value==='10'"),
    ("second", "fill('A2','32')", "q('[aria-label=A2]').value==='32'"),
    ("select", "q('[aria-label=A3]').focus()", "q('.mac-fx strong').innerText==='A3'"),
    ("sheets", "q('[aria-label=A3]').blur(); b('Σ AutoSum').click()", "q('[aria-label=A3]').value==='42'"),
    ("target", "q('[aria-label=A4]').focus()", "q('.mac-fx strong').innerText==='A4'"),
    ("builder", "b('Formula Builder').click()", "q('.mac-builder summary')"),
    ("expand", "q('.mac-builder summary').click()", "q('.mac-builder details').open"),
    ("range", """
        const row=q('.mac-builder .formula-row'), sel=row.querySelector('select');
        sel.value='average';
        sel.dispatchEvent(new Event('change',{bubbles:true}));
        row.querySelectorAll('input').forEach((input,i)=>{
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,['A','1','2'][i]);
            input.dispatchEvent(new Event('input',{bubbles:true}));
        });""", "q('.mac-builder select').value==='average'"),
    ("formula", "b('Build formula').click()", "q('.formula-result code')?.textContent==='=AVERAGE(A1:A2)'"),
    ("insert", "b('Insert into active cell').click()", "q('.mac-fx input').value==='=AVERAGE(A1:A2)'"),
    ("calculate", "q('[aria-label=A4]').blur()", "q('[aria-label=A4]').value==='21'"),
    ("average", "b('Formula Builder').click()", "!q('.mac-builder') && q('[aria-label=A4]').value==='21'"),
    ("deck", "location.hash='#/slides'", "b('Draft editor')"),
    ("draft-deck", "b('Draft editor').click()", "q('.mac-slide')"),
    ("title", "fill('Slide title','Quarterly review')", "q('.mac-slide input').value==='Quarterly review'"),
    ("body", "fill('Slide text','हिन्दी परीक्षण')", "q('.mac-slide textarea').value==='हिन्दी परीक्षण'"),
    ("duplicate", "b('Duplicate').click()", "q('[aria-label=\"Slide 2\"]')"),
    ("slides", "fill('Slide title','December highlights')", "q('.mac-slide input').value==='December highlights'"),
    ("undo", "b('Undo').click()", "q('.mac-slide input').value==='Quarterly review'"),
    ("redo", "b('Redo').click()", "q('.mac-slide input').value==='December highlights'"),
    ("return", "location.hash='#/writer'", "b('Draft editor')"),
    ("return-draft", "b('Draft editor').click()", "q('textarea')?.value.includes('हिन्दी')"),
]


SETTINGS = "--settings" in sys.argv
ASSISTANT = "--assistant" in sys.argv
OFFLINE = "--offline" in sys.argv
PERF = "--perf" in sys.argv
NO_FULLSCREEN = "--no-fullscreen" in sys.argv  # macOS refuses it while the screen is locked
RIBBON = "--ribbon" in sys.argv or PERF
COMMANDS = "--commands" in sys.argv
MORE = "--more" in sys.argv
START = "--start" in sys.argv  # only the steps; macos_performance.py measures the Mac
GO_ON = "--go-on" in sys.argv  # one run that shows every failing step; the result is still a failure
LIVE = ("--live" in sys.argv or RIBBON or COMMANDS or START or MORE) and not OFFLINE
if LIVE:
    JS += editor_tour.LIVE
    STEPS = []


def run(root: Path) -> int:
    global JS
    app = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True)
    launcher.DEFAULT_UI_DIRECTORY = app / "Contents/Resources/ui"
    mac_documents.paths = lambda: bundle_paths(app)
    if os.environ.get("IOAI_TEST_HELPER"):
        helper = Path(os.environ["IOAI_TEST_HELPER"]).resolve(strict=True)
        mac_documents.paths = lambda: (helper, bundle_paths(app)[1])
        launcher.DEFAULT_UI_DIRECTORY = Path("apps/frontend/dist").resolve()
    if SETTINGS:
        sys.frozen = True
        sys._MEIPASS = str(app / "Contents/Frameworks")
        sys.executable = str(app / "Contents/MacOS/Innovative Office AI")
        JS += editor_tour.LIVE + editor_tour.SETTINGS
        STEPS[:] = editor_tour.settings_steps()
    elif ASSISTANT:
        from shutil import copytree

        sys.frozen = True
        sys._MEIPASS = str(app / "Contents/Frameworks")
        sys.executable = str(app / "Contents/MacOS/Innovative Office AI")
        models = Path(os.environ["IOAI_TEST_MODELS"]).resolve(strict=True)
        copytree(models.with_name("assistant-models-lite"), root / "assistant-models-lite", symlinks=True)
        (root / "note.txt").write_text("The project code is PINE42.", encoding="utf-8")
        JS += """
        const ask=()=>[...document.querySelectorAll('.ai-tasks label')].find(x=>x.innerText.includes('Ask a document'));
        const model=()=>document.querySelectorAll('.ai-box select')[1];
        const put=(el,v)=>{
            Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value').set.call(el,v);
            el.dispatchEvent(new Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));
        };
        """
        STEPS[:] = [
            ("local-ai", "location.hash='#/ai'", "b('Attach a TXT file') && ask()"),
            ("question", "ask().click()", "ask().querySelector('input').checked"),
            ("attach", "b('Attach a TXT file').click()", "q('.ai-attachment')?.innerText.includes('note.txt')"),
            ("lite", "put(model(),'lite')", "model().value==='lite'"),
            ("enter", "put(q('.ai-box textarea'),'What is the project code?')", "!b('Send').disabled"),
            ("answer", "b('Send').click()", "q('.ai-history-open') && document.body.innerText.includes('PINE42')"),
            ("clear", "b('New conversation').click()", "!document.body.innerText.includes('PINE42')"),
            ("recall", "q('.ai-history-open').click()", "document.body.innerText.includes('PINE42')"),
        ]
    elif OFFLINE:
        import macos_offline_tools as tools

        sys.frozen = True
        sys._MEIPASS = str(app / "Contents/Frameworks")
        sys.executable = str(app / "Contents/MacOS/Innovative Office AI")
        JS += tools.prepare(root)
        STEPS[:] = tools.STEPS
    elif LIVE:
        from PIL import Image

        sys.frozen = True
        sys._MEIPASS = str(app / "Contents/Frameworks")
        sys.executable = str(app / "Contents/MacOS/Innovative Office AI")
        Image.new("RGB", (120, 80), "#407be2").save(root / "test.png")
        STEPS[:] = (editor_tour.command_steps() if COMMANDS else editor_tour.more_steps() if MORE
                    else editor_tour.live_steps())
        # It would open the Mac's own print window, and nobody is here to close it.
        STEPS[:] = [step for step in STEPS if step[0] != "pdf-print"]
        if START:
            JS += editor_tour.SETTINGS
            STEPS[:] = editor_tour.start_steps(True)
        if RIBBON:
            STEPS[:] = editor_tour.perf_tour() if PERF else [
                step for step in editor_tour.ribbon_tour() if not (NO_FULLSCREEN and "fullscreen" in step[0])]
    else:
        for i in reversed(range(len(STEPS))):
            if STEPS[i][2] == "b('Draft editor')":
                name, action, _ = STEPS[i]
                STEPS[i] = (name, action, "tab('File')")
                STEPS.insert(i+1, (name+"-file", "tab('File').click()", "b('Draft editor')"))
    report = Path("reports/desktop/screens") if LIVE else Path("reports/platform/editor")
    if RIBBON:
        report = Path("reports/desktop/ribbon")
    if COMMANDS:
        report = Path("reports/desktop/commands/screens")
    if OFFLINE:
        report = Path("reports/offline/screens")
    report.mkdir(parents=True, exist_ok=True)
    original = macos._queue_native_application_load
    passed = []

    def load(window: Any) -> None:
        if SETTINGS:
            from core import document_views

            document_views.set_save_picker(lambda ext, *_: str(root / ("starter" + ext)))
        elif ASSISTANT:
            from core import document_views

            document_views.set_text_picker(lambda: str(root / "note.txt"))
        elif OFFLINE:
            tools.pickers(root)
        elif LIVE:
            from core import document_views

            document_views.set_image_picker(lambda: str(root / "test.png"))
            if MORE:
                editor_tour.sample_pdf(root / "in.pdf")
                document_views.set_file_picker(lambda: str(root / "in.pdf"))
            document_views.set_save_picker(lambda ext, *_: str(root / ("sample" + ext)))
        print("QA load requested", flush=True)
        original(window)

        def start() -> None:
            view = cocoa.BrowserView.instances[window.uid].webview
            view.window().setContentSize_((1220, 700 if LIVE else 775))
            if LIVE:
                minimum = view.window().contentMinSize()
                if (minimum.width, minimum.height) != (520, 560):
                    raise AssertionError(f"Unexpected Cocoa content minimum {minimum}")
                print("PASS native minimum", flush=True)
            view.window().setTitle_("Editor checks · Please wait, this window closes by itself")
            view.window().setIgnoresMouseEvents_(True)  # the person at this Mac may be working meanwhile
            if LIVE or OFFLINE or ASSISTANT or SETTINGS:
                view.window().orderFront_(None)
            else:
                view.window().orderBack_(None)

            def step(index: int) -> None:
                if index == len(STEPS):
                    window.destroy()
                    return
                name, action, check = STEPS[index]
                if name in editor_tour.SIZES:
                    view.window().setContentSize_(editor_tour.SIZES[name])
                    print(name, view.bounds().size, flush=True)
                started = time.monotonic()
                deadline = started + (7 if GO_ON else 20)

                def snapshot(image: Any, error: Any) -> None:
                    if error or image is None:
                        print("Snapshot failed", name, flush=True)
                        window.destroy()
                        return
                    bitmap = AppKit.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
                    png = bitmap.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
                    (report / (name + ".png")).write_bytes(bytes(png))
                    if name in passed or GO_ON:
                        step(index + 1)
                    else:
                        window.destroy()

                def capture() -> None:
                    view.takeSnapshotWithConfiguration_completionHandler_(None, snapshot)

                def poll() -> None:
                    view.evaluateJavaScript_completionHandler_(
                        JS + "const r=(" + check + "); return typeof r==='string'?r:!!r})()", checked)

                def checked(value: Any, error: Any) -> None:
                    if error or time.monotonic() > deadline or str(value).startswith("error "):
                        print("FAIL", name, error or value, flush=True)
                        capture()
                    elif not value:
                        AppHelper.callLater(0.2, poll)
                    else:
                        print("PASS", name, round(time.monotonic() - started, 3),
                              value if isinstance(value, str) else "", flush=True)
                        passed.append(name)
                        if RIBBON or name in (
                            "budget-edit", "training-edit",
                            "home", "white", "midnight", "system", "diagnostics", "completed", "macro-policy",
                            "range", "answer", "recall", "pinned", "gallery", "builder", "pptx",
                            "pdf-preview", "pdf-result", "ocr-text", "hindi", "translated", "unlocked",
                            "small-drawer", "last-link", "wide-drawer", "collapse", "context", "filter",
                            "size", "budget", "sheet-value",
                            "heading", "sheets", "slides-open", "slides", "preview", "live", "average", "writer",
                            "home-tab", "drawer", "image", "toolbar", "show", "search-term", "recovery", "restored",
                        ):
                            AppHelper.callLater(0.4, capture)
                        else:
                            AppHelper.callLater(0.2, step, index + 1)

                view.evaluateJavaScript_completionHandler_(JS + action + "})()", checked)

            step(0)

        def checked_start() -> None:
            try:
                start()
            except Exception:
                import traceback

                traceback.print_exc()
                window.destroy()

        AppHelper.callLater(2, checked_start)

    macos._queue_native_application_load = load
    if LIVE or ASSISTANT or SETTINGS:
        import secrets

        import Security as sec

        from engine import assistant_history, mac_checkpoints

        service = "com.innovativeofficeai.test." + secrets.token_hex(16)
        if ASSISTANT:
            assistant_history._MAC_SERVICE = service
        else:
            mac_checkpoints._SERVICE = service
        try:
            result = launcher.main(["--data-dir", str(root)])
        finally:
            sec.SecItemDelete({sec.kSecClass: sec.kSecClassGenericPassword, sec.kSecAttrService: service})
    else:
        result = launcher.main(["--data-dir", str(root)])
    if COMMANDS and not result:
        lost = editor_tour.missing(root)
        for file in root.glob("sample.*"):
            (report.parent / file.name).write_bytes(file.read_bytes())
        print("FAIL saved commands " + "; ".join(lost) if lost else "PASS saved commands", flush=True)
        if lost:
            return 1
    if MORE and not result:
        lost = editor_tour.more_missing(root)
        print("FAIL composed word " + "; ".join(lost) if lost else "PASS composed word", flush=True)
        if lost:
            return 1
    if LIVE and not COMMANDS and not MORE and not PERF and (root / "sample.docx").exists():
        import zipfile

        with zipfile.ZipFile(root / "sample.docx") as doc:
            if (root / "test.png").exists() and not any(n.startswith("word/media/") for n in doc.namelist()):
                print("FAIL inserted image", flush=True)
                return 1
            xml = doc.read("word/document.xml").decode()
            wanted = ("Office report", "भारत", "Times New Roman", "<w:tbl>", 'w:val="44"')
            missing = [tag for tag in wanted if tag not in xml]
            if missing:
                print("FAIL saved formatting", missing, flush=True)
                return 1
            print("PASS saved formatting", flush=True)
    if LIVE and not RIBBON and not COMMANDS and not MORE and not START and not result and len(passed) == len(STEPS):
        import zipfile

        with zipfile.ZipFile(root / "sample.xlsx") as workbook:
            if (b'Budget' not in workbook.read("xl/workbook.xml")
                    or "भारत" not in workbook.read("xl/sharedStrings.xml").decode()):
                print("FAIL saved worksheets", flush=True)
                return 1
            if not any(b'SUM(B2:B50)' in workbook.read(name)
                       for name in workbook.namelist() if name.startswith("xl/worksheets/")):
                print("FAIL workbook formula", flush=True)
                return 1
            print("PASS saved worksheets and formula", flush=True)
    if OFFLINE and not result and len(passed) == len(STEPS):
        tools.verify(root)
    if SETTINGS and not result and len(passed) == len(STEPS):
        import sqlite3
        import zipfile
        from contextlib import closing

        from core import app_settings

        with zipfile.ZipFile(root / "starter.xlsx") as book:
            first = book.read("xl/worksheets/sheet1.xml")
            if b"SUM(" not in first:
                raise AssertionError("Saved budget does not contain a total formula")
        with zipfile.ZipFile(root / "starter.pptx") as slides:
            if "ppt/slides/slide3.xml" not in slides.namelist():
                raise AssertionError("Saved training presentation does not contain its slides")
        print("PASS budget and training exports", flush=True)
        database, = (root / "backups").glob("app-*.sqlite3")
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise AssertionError("Backup is not intact")
        if app_settings.load(root).theme != "system":
            raise AssertionError("Theme was not retained")
        print("PASS local settings and SQLite backup integrity", flush=True)
    if LIVE and not RIBBON and not COMMANDS and not MORE and not START and not result and len(passed) == len(STEPS):
        with zipfile.ZipFile(root / "sample.pptx") as slides:
            if "ppt/slides/slide2.xml" not in slides.namelist():
                return 1
        if not (root / "sample.pdf").read_bytes().startswith(b"%PDF-"):
            return 1
        print("PASS saved presentation and PDF", flush=True)
    if not result and len(passed) == len(STEPS):
        from shutil import copyfile

        for stem in ("sample.docx", "sample.xlsx", "sample.pdf", "sample.pptx",
                     "starter.xlsx", "starter.pptx",
                     "scan.docx", "translation.docx", "turned.pdf", "scan.txt", "translation.txt", "scan.xlsx"):
            if (root / stem).is_file():
                copyfile(root / stem, report.parent / stem)
    return result or int(len(passed) != len(STEPS))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="office-editor-") as directory:
        sys.exit(run(Path(directory).resolve()))
