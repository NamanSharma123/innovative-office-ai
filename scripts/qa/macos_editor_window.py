"""Synthetic editor interactions in the real Cocoa shell with a temporary data directory."""
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import AppKit
from PyObjCTools import AppHelper
from webview.platforms import cocoa

from engine import mac_documents
from ioai_launcher import __main__ as launcher
from ioai_launcher import macos

JS = """(()=>{
const q=s=>document.querySelector(s);
const b=name=>[...document.querySelectorAll('button')].find(t=>t.innerText.trim()===name);
const fill=(name,v)=>{
    const t=q('[aria-label="'+name+'"]');
    t.focus();
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(t),'value').set.call(t,v);
    t.dispatchEvent(new Event('input',{bubbles:true}));
};
"""
STEPS = [
    ("open", "location.hash='#/writer'", "q('textarea')"),
    ("writer", r"fill('Document text','Quarterly review\n\nहिन्दी परीक्षण\n\nProject update for December.')",
     "q('textarea').value.includes('हिन्दी')"),
    ("heading", "b('First line as heading').click()", "q('[data-format=heading]')"),
    ("preview", "b('LibreOffice preview').click()", "q('.mac-preview img')?.naturalWidth===960"),
    ("edit", "b('Back to editing').click()", "!q('.mac-preview')"),
    ("side", "b('Live preview').click()", "q('.mac-live')"),
    ("live", "fill('Heading','Quarterly report')", "q('.mac-live img')?.naturalWidth===960"),
    ("grid", "location.hash='#/sheets'", "q('.mac-cells')"),
    ("first", "fill('A1','10')", "q('[aria-label=A1]').value==='10'"),
    ("second", "fill('A2','32')", "q('[aria-label=A2]').value==='32'"),
    ("select", "q('[aria-label=A3]').focus()", "q('.mac-fx strong').innerText==='A3'"),
    ("sheets", "q('[aria-label=A3]').blur(); b('Σ AutoSum').click()", "q('[aria-label=A3]').value==='42'"),
    ("deck", "location.hash='#/slides'", "q('.mac-slide')"),
    ("title", "fill('Slide title','Quarterly review')", "q('.mac-slide input').value==='Quarterly review'"),
    ("body", "fill('Slide text','हिन्दी परीक्षण')", "q('.mac-slide textarea').value==='हिन्दी परीक्षण'"),
    ("duplicate", "b('Duplicate').click()", "q('[aria-label=\"Slide 2\"]')"),
    ("slides", "fill('Slide title','December highlights')", "q('.mac-slide input').value==='December highlights'"),
    ("undo", "b('Undo').click()", "q('.mac-slide input').value==='Quarterly review'"),
    ("redo", "b('Redo').click()", "q('.mac-slide input').value==='December highlights'"),
    ("return", "location.hash='#/writer'", "q('textarea')?.value.includes('हिन्दी')"),
]


def run(root: Path) -> int:
    app = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True)
    mac_documents.paths = lambda: (app / "Contents/Helpers/ioai-office", app.parent / "Engine/LibreOffice.app")
    report = Path("reports/mac-editor")
    report.mkdir(parents=True, exist_ok=True)
    original = macos._queue_native_application_load
    passed = []

    def load(window: Any) -> None:
        original(window)

        def start() -> None:
            view = cocoa.BrowserView.instances[window.uid].webview
            view.window().setContentSize_((1220, 775))
            view.window().setTitle_("Editor checks · Temporary synthetic documents")
            view.window().orderBack_(None)

            def step(index: int) -> None:
                if index == len(STEPS):
                    window.destroy()
                    return
                name, action, check = STEPS[index]
                deadline = time.monotonic() + 60

                def snapshot(image: Any, error: Any) -> None:
                    if error or image is None:
                        print("Snapshot failed", name, flush=True)
                        window.destroy()
                        return
                    bitmap = AppKit.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
                    png = bitmap.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
                    (report / (name + ".png")).write_bytes(bytes(png))
                    if name in passed:
                        step(index + 1)
                    else:
                        window.destroy()

                def capture() -> None:
                    view.takeSnapshotWithConfiguration_completionHandler_(None, snapshot)

                def poll() -> None:
                    view.evaluateJavaScript_completionHandler_(JS + "return !!(" + check + ")})()", checked)

                def checked(value: Any, error: Any) -> None:
                    if error or time.monotonic() > deadline:
                        print("FAIL", name, error, flush=True)
                        capture()
                    elif not value:
                        AppHelper.callLater(0.2, poll)
                    else:
                        print("PASS", name, flush=True)
                        passed.append(name)
                        if name in ("heading", "sheets", "slides", "preview", "live"):
                            AppHelper.callLater(0.4, capture)
                        else:
                            AppHelper.callLater(0.2, step, index + 1)

                view.evaluateJavaScript_completionHandler_(JS + action + "})()", checked)

            step(0)

        AppHelper.callLater(2, start)

    macos._queue_native_application_load = load
    result = launcher.main(["--data-dir", str(root)])
    return result or int(len(passed) != len(STEPS))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="office-editor-") as directory:
        sys.exit(run(Path(directory).resolve()))
