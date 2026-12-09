"""Reads the plain text out of a document for the writing assistant. Runs inside the parser container (ADR 0006).

The file is untrusted. Only text is taken: no formula is calculated, no macro, link or embedded object is followed, and
every read is bounded. Office files are zip archives of XML; an XML part that declares a document type is refused, so
no entity is ever expanded.
"""

import json
import re
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from jobs.registry import JobFailed

SUFFIXES = (".txt", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".pdf")
MAX_INPUT_BYTES = 50 * 1024 * 1024
MAX_CHARS = 60_000
_MAX_PART_BYTES = 20 * 1024 * 1024
_MAX_TOTAL_BYTES = 60 * 1024 * 1024
_MAX_ENTRIES = 5_000
_MAX_PAGES = 500


class _Text:
    """Collects lines until the limit, and remembers that something was left out."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.size = 0
        self.truncated = False

    def add(self, line: str) -> bool:
        line = line.strip()
        if not line:
            return not self.truncated
        room = MAX_CHARS - self.size
        if len(line) >= room:
            self.parts.append(line[:room])
            self.size = MAX_CHARS
            self.truncated = True
            return False
        self.parts.append(line)
        self.size += len(line) + 1
        return True


class _Archive:
    def __init__(self, path: Path) -> None:
        self.source = zipfile.ZipFile(path)
        if len(self.source.infolist()) > _MAX_ENTRIES:
            raise JobFailed("document_too_complex")
        self.read_bytes = 0

    def names(self) -> list[str]:
        return self.source.namelist()

    def xml(self, name: str) -> ElementTree.Element:
        try:
            with self.source.open(name) as handle:
                # The size in the archive's directory can lie, so the read itself is bounded.
                data = handle.read(_MAX_PART_BYTES + 1)
        except KeyError as error:
            raise JobFailed("unreadable_document") from error
        self.read_bytes += len(data)
        if len(data) > _MAX_PART_BYTES or self.read_bytes > _MAX_TOTAL_BYTES:
            raise JobFailed("document_too_complex")
        # Office files never declare a document type; one that does is trying to define entities. A zero byte means
        # UTF-16 or UTF-32, which the parser would detect by itself and in which this search would find nothing.
        if b"\x00" in data or b"<!DOCTYPE" in data or not data.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"<"):
            raise JobFailed("unreadable_document")
        return ElementTree.fromstring(data)  # noqa: S314 - no document type, bounded size


def _local(element: ElementTree.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _paragraphs(root: ElementTree.Element, paragraph: tuple[str, ...], run: str) -> Iterator[str]:
    for element in root.iter():
        if _local(element) in paragraph:
            yield "".join(child.text or "" for child in element.iter() if _local(child) == run)


def _numbered(names: list[str], pattern: str) -> list[str]:
    found = [(int(match.group(1)), name) for name in names if (match := re.fullmatch(pattern, name))]
    return [name for _, name in sorted(found)]


def _docx(archive: _Archive, out: _Text) -> None:
    for line in _paragraphs(archive.xml("word/document.xml"), ("p",), "t"):
        if not out.add(line):
            return


def _pptx(archive: _Archive, out: _Text) -> None:
    for number, name in enumerate(_numbered(archive.names(), r"ppt/slides/slide(\d+)\.xml"), start=1):
        out.add(f"Slide {number}")
        for line in _paragraphs(archive.xml(name), ("p",), "t"):
            if not out.add(line):
                return


def _xlsx(archive: _Archive, out: _Text) -> None:
    shared: list[str] = []
    if "xl/sharedStrings.xml" in archive.names():
        shared = list(_paragraphs(archive.xml("xl/sharedStrings.xml"), ("si",), "t"))
    for number, name in enumerate(_numbered(archive.names(), r"xl/worksheets/sheet(\d+)\.xml"), start=1):
        out.add(f"Sheet {number}")
        for row in (element for element in archive.xml(name).iter() if _local(element) == "row"):
            cells = []
            for cell in (child for child in row if _local(child) == "c"):
                kind = cell.get("t")
                if kind == "inlineStr":
                    value = "".join(child.text or "" for child in cell.iter() if _local(child) == "t")
                else:
                    value = next((child.text or "" for child in cell if _local(child) == "v"), "")
                    if kind == "s":
                        index = int(value) if value.isdecimal() else -1
                        value = shared[index] if 0 <= index < len(shared) else ""
                if value:
                    cells.append(f"{cell.get('r', '')}={value}")
            if not out.add("; ".join(cells)):
                return


def _opendocument(archive: _Archive, out: _Text) -> None:
    for element in archive.xml("content.xml").iter():
        if _local(element) in ("p", "h") and not out.add("".join(element.itertext())):
            return


def _pdf(path: Path, out: _Text) -> None:
    import pypdfium2

    document = pypdfium2.PdfDocument(path.read_bytes())
    try:
        if len(document) > _MAX_PAGES:
            out.truncated = True
        for index in range(min(len(document), _MAX_PAGES)):
            for line in document[index].get_textpage().get_text_range().splitlines():
                if not out.add(line):
                    return
    finally:
        document.close()


def _plain(path: Path, out: _Text) -> None:
    with path.open("rb") as handle:
        data = handle.read(MAX_CHARS * 4 + 4)
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    for line in data.decode(encoding, errors="replace").splitlines():
        if not out.add(line):
            return


_ZIPPED: dict[str, Callable[[_Archive, _Text], None]] = {
    ".docx": _docx, ".xlsx": _xlsx, ".pptx": _pptx, ".odt": _opendocument, ".ods": _opendocument,
    ".odp": _opendocument,
}


def read_text(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix not in SUFFIXES:
        raise JobFailed("unsupported_type")
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise JobFailed("input_too_large")
    out = _Text()
    try:
        if suffix == ".pdf":
            _pdf(path, out)
        elif suffix == ".txt":
            _plain(path, out)
        else:
            archive = _Archive(path)
            with archive.source:
                _ZIPPED[suffix](archive, out)
    except JobFailed:
        raise
    except MemoryError:
        raise
    except Exception as error:
        raise JobFailed("unreadable_document") from error
    if not out.parts:
        raise JobFailed("no_text")
    return {"text": "\n".join(out.parts), "truncated": out.truncated}


def run(params: dict[str, Any], workdir: Path, report: Callable[[int], None]) -> dict[str, Any]:
    """Worker entry point: writes result.json into the staging folder."""
    found = read_text(Path(params["inputs"][0]))
    encoded = json.dumps(found, ensure_ascii=False).encode("utf-8", errors="replace")
    (Path(params["staging"]) / "result.json").write_bytes(encoded)
    return {}
