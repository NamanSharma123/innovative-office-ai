"""Typed drafts only, on the Mac and on Linux. Never send a picked file, URL or command to LibreOfficeKit.

The names `mac_*` are history: the Mac was first. What differs on Linux is in `linux_bundle` and `jobs.linux_office`."""

import base64
import gc
import io
import os
import platform
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from PIL import Image

from engine import linux_bundle, windows_bundle
from engine.mac_bundle import bundle_paths, ensure_engine
from engine.text_documents import clean

KINDS = ("writer", "sheets", "slides")
EXT = dict(zip(KINDS, (".docx", ".xlsx", ".pptx"), strict=True))
_PROFILE = """
(version 1)(deny default)(import "system.sb")
(allow process-exec (literal (param "PROGRAM")))
(deny process-fork)
(allow file-read* file-map-executable (subpath (param "LO")) (subpath (param "BIN")))
(allow file-read-metadata (path-ancestors (param "LO")) (path-ancestors (param "JOB")))
(allow file-read* file-write* (subpath (param "JOB")))
(deny network*)
"""
_HEADER = """<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
 xmlns:of="urn:oasis:names:tc:opendocument:xmlns:of:1.2"
 xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" office:version="1.3">
 <office:automatic-styles>
 <style:style style:name="Box" style:family="graphic">
 <style:graphic-properties draw:fill="none" draw:stroke="none"/></style:style>
 <style:style style:name="Title" style:family="paragraph">
 <style:text-properties fo:font-size="30pt" fo:font-weight="bold" fo:color="#233680"/></style:style>
 <style:style style:name="Body" style:family="paragraph">
 <style:text-properties fo:font-size="21pt" fo:color="#243450"/></style:style>
 <style:style style:name="Wide" style:family="table-column">
 <style:table-column-properties style:column-width="4cm"/></style:style>
 </office:automatic-styles><office:body>"""


def paths() -> tuple[Path, Path]:
    if sys.platform == "linux":
        return linux_bundle.packaged(
            Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parents[3] / "build" / "linux-office")
    if sys.platform == "win32":
        return windows_bundle.packaged(
            Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parents[3] / "build" / "windows-office")
    if getattr(sys, "frozen", False):
        contents = Path(sys.executable).resolve().parents[1]
        return bundle_paths(contents.parent)
    build = Path(__file__).resolve().parents[3] / "build"
    return build / "helpers/ioai-office", build / "Engine/LibreOffice.app"


def available() -> bool:
    helper, office = paths()
    if sys.platform == "linux":
        return platform.machine() == "x86_64" and helper.is_file() and not office.is_symlink() and office.is_dir()
    if sys.platform == "win32":
        return platform.machine() == "AMD64" and helper.is_file() and not office.is_junction() and office.is_dir()
    return (sys.platform == "darwin" and helper.is_file() and not office.is_symlink() and office.is_dir()
            and Path("/usr/bin/sandbox-exec").is_file())


def launch(helper: Path, engine: Path, job: Path, port: int, kind: int, page: int,
           mode: str) -> tuple[list[str], dict[str, str]]:
    """The command and environment of one closed-in engine. `port` is ours: reaching it would mean an open network."""
    if sys.platform == "linux":
        from jobs import linux_office

        return linux_office.command(helper, engine, job, str(port), str(kind), str(page), mode)
    return [
        "/usr/bin/sandbox-exec", "-D", f"PROGRAM={helper}", "-D", f"BIN={helper.parent}",
        "-D", f"JOB={job}", "-D", f"LO={engine}", "-p", _PROFILE, str(helper),
        str(engine / "Contents"), job.as_uri(), str(port), str(kind), str(page), mode,
    ], {"HOME": str(job), "TMPDIR": str(job) + "/", "XDG_CACHE_HOME": str(job),
        "PATH": "/usr/bin:/bin", "USER": "office", "LANG": "en_US.UTF-8"}


def start(helper: Path, engine: Path, job: Path, port: int, kind: int, page: int, mode: str) -> Any:
    """One closed-in engine with its two pipes: a `Popen`, or on Windows something with the same few parts."""
    if sys.platform == "win32":
        from jobs import windows_office

        return windows_office.Engine(
            [str(helper), str(engine), str(job), str(port), str(kind), str(page), mode], job)
    command, environment = launch(helper, engine, job, port, kind, page, mode)
    return subprocess.Popen(  # noqa: S603 - fixed sandbox and pinned engine, no user command
        command, cwd=job, env=environment,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )


def discard(folder: tempfile.TemporaryDirectory[str]) -> None:
    """Removes a document's private folder. Windows lets go of the files of an ended process a moment later."""
    end = time.monotonic() + 5
    while True:
        try:
            folder.cleanup()
            return
        except PermissionError:
            if sys.platform != "win32" or time.monotonic() > end:
                raise
            time.sleep(0.1)


def validate(kind: str, text: str, page: int, style: str) -> None:
    parts = text.split("\f") if kind == "slides" else [text]
    if (kind not in KINDS or not text.strip() or len(text) > 50000 or len(parts) > 30
            or not 0 <= page < len(parts) or any(clean(part) != part for part in parts)
            or style not in ("plain", "heading", "bold")):
        raise ValueError("invalid draft")
    if kind == "sheets":
        rows = text.split("\n")
        if len(rows) > 500 or any(len(row.split("\t")) > 26 or any(
                len(cell) > 2000 for cell in row.split("\t")) for row in rows):
            raise ValueError("sheet too large")


def _paragraph(value: str) -> str:
    return escape(value).replace(" ", "<text:s/>").replace("\t", "<text:tab/>")


def _cell(value: str, column: str, row: int) -> str:
    attrs = 'office:value-type="string"'
    if len(value) <= 15 and re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", value):
        attrs = f'office:value-type="float" office:value="{value}"'
    # Only allowlisted aggregates over earlier rows in this column. Never forward a formula string from the UI.
    match = re.fullmatch(
        r"=(SUM|AVERAGE|COUNT|COUNTA|MIN|MAX)\(([A-Z])([1-9][0-9]{0,2}):\2([1-9][0-9]{0,2})\)", value
    )
    if match and 0 < int(match[3]) <= int(match[4]) < row and match[2] == column:
        start, end = int(match[3]), int(match[4])
        formula = f"of:={match[1]}([.{column}{start}:.{column}{end}])"
        return f'<table:table-cell table:formula="{formula}" office:value-type="float"/>'
    return f'<table:table-cell {attrs}><text:p>{_paragraph(value)}</text:p></table:table-cell>'


def _sheet(text: str) -> str:
    rows = []
    for number, line in enumerate(text.split("\n"), 1):
        cells = "".join(_cell(v, chr(65 + i), number) for i, v in enumerate(line.split("\t")))
        rows.append(f"<table:table-row>{cells}</table:table-row>")
    return ('<table:table table:name="Sheet1"><table:table-column table:style-name="Wide" '
            'table:number-columns-repeated="26"/>' + "".join(rows) + "</table:table>")


def _slide(number: int, slide: str) -> str:
    title, *lines = slide.split("\n")
    body = "".join(f'<text:p text:style-name="Body">{_paragraph(line)}</text:p>' for line in lines)
    return f"""<draw:page draw:name="Slide {number}">
    <draw:frame draw:style-name="Box" svg:x="2cm" svg:y="1cm" svg:width="24cm" svg:height="3cm">
    <draw:text-box><text:p text:style-name="Title">{_paragraph(title)}</text:p></draw:text-box></draw:frame>
    <draw:frame draw:style-name="Box" svg:x="2cm" svg:y="4cm" svg:width="24cm" svg:height="10cm">
    <draw:text-box>{body}</draw:text-box></draw:frame></draw:page>"""


def _source(job: Path, kind: str, text: str, style: str) -> None:
    if kind == "writer":
        from docx import Document

        document = Document()
        for index, line in enumerate(text.split("\n")):
            para = document.add_paragraph(style="Heading 1" if not index and style == "heading" else "Normal")
            run = para.add_run(line)
            if style == "bold":
                run.bold = True
        document.save(job / "input.docx")
        # The parts of a python-docx document refer to each other. Left to itself Python kept up to 300 MB of them.
        del document, para, run
        gc.collect()
        return
    if kind == "sheets":
        name, tag, content = "input.ods", "spreadsheet", _sheet(text)
    else:
        name, tag = "input.odp", "presentation"
        content = "".join(_slide(i, part) for i, part in enumerate(text.split("\f"), 1))
    mime = "application/vnd.oasis.opendocument." + tag
    with zipfile.ZipFile(job / name, "x") as archive:
        archive.writestr("mimetype", mime)
        archive.writestr("content.xml", f"{_HEADER}<office:{tag}>{content}</office:{tag}>"
                         "</office:body></office:document-content>")
        archive.writestr("META-INF/manifest.xml", f"""<manifest:manifest
          xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">
          <manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/>
          <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
          </manifest:manifest>""")


def read(path: Path, limit: int = 8388608) -> bytes:
    if sys.platform == "win32":
        if path.is_symlink() or path.is_junction():
            raise ValueError("invalid file")
        flags = os.O_RDONLY | os.O_BINARY
    else:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError("invalid file")
        data = file.read(limit + 1)
        if not 0 < len(data) <= limit:
            raise ValueError("invalid size")
        return data


def docx_pdf(document: bytes) -> bytes:
    """A PDF of a DOCX that this application has just written. Never call it with a picked file."""
    return render("writer", "document", pdf=True, document=document)[0]


@contextmanager
def _private_folder() -> Iterator[Path]:
    folder = tempfile.TemporaryDirectory(prefix="office-")
    try:
        yield Path(folder.name).resolve()
    finally:
        discard(folder)


def render(kind: str, text: str, page: int = 0, style: str = "plain", pdf: bool = False,
           document: bytes | None = None) -> tuple[bytes, str]:
    validate(kind, text, page, style)
    helper, office = paths()
    ensure_engine(office)
    with _private_folder() as root, socket.create_server(("127.0.0.1", 0)) as server:
        (root / "canary").write_bytes(b"private")
        job = root / "job"
        job.mkdir(mode=0o700)
        if document is None:
            _source(job, kind, text, style)
        else:
            (job / "input.docx").write_bytes(document)
        index = KINDS.index(kind)
        engine = start(helper, office, job, server.getsockname()[1], index, page, "pdf" if pdf else "office")
        engine.stdin.close()
        try:
            code = engine.wait(timeout=45)
        except subprocess.TimeoutExpired:
            engine.kill()
            engine.wait()
            raise
        finally:
            engine.stdout.close()
        if code:
            raise subprocess.CalledProcessError(code, "office engine")
        height = (1230, 720, 540)[index]
        tile = Image.frombytes("RGBA", (960, height), read(job / "page.raw"), "raw", "BGRA")
        out = io.BytesIO()
        tile.save(out, "PNG")
        return read(job / ("output.pdf" if pdf else "output" + EXT[kind])), base64.b64encode(out.getvalue()).decode()
