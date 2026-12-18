"""Synthetic-only LibreOfficeKit probe inside the development Cocoa window. No file picker or network."""

import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

from docx import Document
from PIL import Image

from engine.text_documents import write_xlsx

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "build/lo-test"
BUNDLE = BASE / "volume/LibreOffice.app/Contents"
PROFILE = """
(version 1)(deny default)(import "system.sb")
(allow process-exec (literal (param "PROGRAM")))
(allow file-read* file-map-executable (subpath (param "LO")) (subpath (param "BIN")))
(allow file-read-metadata (path-ancestors (param "LO")) (path-ancestors (param "JOB")))
(allow file-read* file-write* (subpath (param "JOB")))
(deny network*)
"""
SLIDE = """<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 office:mimetype="application/vnd.oasis.opendocument.presentation" office:version="1.3">
 <office:body><office:presentation><draw:page draw:name="First">
 <draw:frame svg:x="2cm" svg:y="2cm" svg:width="14cm" svg:height="4cm">
 <draw:text-box><text:p>Innovative Office | Slide 1</text:p></draw:text-box></draw:frame>
 </draw:page></office:presentation></office:body></office:document>"""


def exercise() -> Path:
    job = Path(tempfile.mkdtemp(dir=BASE, prefix="run."))
    print(job, flush=True)
    source = Document()
    source.add_paragraph("Original sample")
    source.save(job / "input.docx")
    write_xlsx("Office\t123\nTotal\t456", job / "input.xlsx")
    with zipfile.ZipFile(job / "input.odp", "x") as deck:
        deck.writestr("mimetype", "application/vnd.oasis.opendocument.presentation")
        deck.writestr("content.xml", SLIDE.replace("office:document", "office:document-content"))
        deck.writestr("META-INF/manifest.xml", """<manifest:manifest
          xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">
          <manifest:file-entry manifest:full-path="/"
             manifest:media-type="application/vnd.oasis.opendocument.presentation"/>
          <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
          </manifest:manifest>""")
    program = BASE / "bin" / "probe"
    command = ["/usr/bin/time", "-l", "/usr/bin/sandbox-exec", "-D", f"PROGRAM={program}",
               "-D", f"BIN={program.parent}", "-D", f"JOB={job}", "-D", f"LO={BASE / 'volume'}",
               "-p", PROFILE, str(program), str(BUNDLE), job.as_uri()]
    with (job / "probe.log").open("xb") as log:
        subprocess.run(command, check=True, cwd=job, timeout=60, stderr=log,  # noqa: S603 - fixed test tool
                       env={"HOME": str(job), "TMPDIR": str(job) + "/", "XDG_CACHE_HOME": str(job),
                            "PATH": "/usr/bin:/bin", "USER": "test", "LANG": "en_US.UTF-8"})
    if Document(job / "edited.docx").paragraphs[0].text != "English edit | हिन्दी परीक्षण Original sample":
        raise RuntimeError("DOCX text did not survive reopen")
    for name in ("writer", "xlsx", "pptx"):
        pixels = (job / f"{name}.raw").read_bytes()
        tile = Image.frombytes("RGBA", (1000, 600), pixels, "raw", "BGRA")
        if tile.convert("RGB").getextrema()[0][0] == 255:
            raise RuntimeError("empty tile")
        tile.save(job / f"{name}.png")
    return job


def demo():
    from AppKit import NSColor, NSImage, NSImageView, NSTextField, NSView
    from PyObjCTools import AppHelper
    from webview.platforms import cocoa

    from ioai_launcher import macos
    from ioai_launcher.__main__ import main

    original = macos._queue_native_application_load

    def attach(window):
        original(window)

        def show():
            view = cocoa.BrowserView.instances[window.uid].webview
            width, height = view.bounds().size
            panel = NSView.alloc().initWithFrame_(((width - 580, 0), (580, height)))
            panel.setWantsLayer_(True)
            panel.layer().setBackgroundColor_(NSColor.windowBackgroundColor().CGColor())
            view.addSubview_(panel)
            label = NSTextField.labelWithString_("LibreOfficeKit  •  Running synthetic test…")
            label.setFrame_(((20, height - 40), (540, 24)))
            panel.addSubview_(label)

            def display(job):
                label.setStringValue_("LibreOfficeKit   /   Synthetic test   /   DOCX saved and reopened")
                row = int((height - 60) / 3)
                for index, (name, title) in enumerate((("writer", "Writer   •   DOCX"), ("xlsx", "Sheets   •   XLSX"),
                                                       ("pptx", "Slides   •   PPTX"))):
                    y = height - 48 - (index + 1) * row
                    caption = NSTextField.labelWithString_(title)
                    caption.setFrame_(((20, y + row - 22), (540, 20)))
                    panel.addSubview_(caption)
                    tile = Image.open(job / f"{name}.png")
                    tile.crop((0, 0, 660, 226)).save(job / f"{name}-top.png")
                    image = NSImage.alloc().initWithContentsOfFile_(str(job / f"{name}-top.png"))
                    image_view = NSImageView.alloc().initWithFrame_(((20, y), (540, row - 26)))
                    image_view.setImage_(image)
                    panel.addSubview_(image_view)

            def worker():
                try:
                    job = exercise()
                except Exception:
                    AppHelper.callAfter(label.setStringValue_, "LibreOfficeKit test failed. Check probe.log.")
                    raise
                AppHelper.callAfter(display, job)

            threading.Thread(target=worker, daemon=True).start()

        AppHelper.callLater(1.5, show)

    macos._queue_native_application_load = attach
    return main([])


if __name__ == "__main__":
    if sys.argv[1:] == ["--headless"]:
        exercise()
    else:
        sys.exit(demo())
