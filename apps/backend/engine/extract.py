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


# The only paragraph formats taken over from a document: "<style>|<alignment>|<b><i>".
STYLES = {"title": "title", "heading1": "h1", "heading2": "h2", "heading3": "h3", "listbullet": "bullet",
          "listnumber": "number"}
ALIGNMENTS = {"center": "center", "right": "right", "end": "right", "both": "justify"}


def _on(properties: ElementTree.Element | None, name: str) -> bool:
    found = next((item for item in properties if _local(item) == name), None) if properties is not None else None
    if found is None:
        return False
    return next((value for key, value in found.items() if key.endswith("}val")), "1") not in ("0", "false", "off")


def _child(element: ElementTree.Element | None, name: str) -> ElementTree.Element | None:
    return next((item for item in element if _local(item) == name), None) if element is not None else None


def _value(element: ElementTree.Element | None) -> str:
    return next((value for key, value in element.items() if key.endswith("}val")), "") if element is not None else ""


def _formatted(element: ElementTree.Element) -> tuple[str, str]:
    text, bold, italic = [], True, True
    for run in (item for item in element.iter() if _local(item) == "r"):
        part = "".join((item.text or "") if _local(item) == "t" else " " for item in run
                       if _local(item) in ("t", "tab", "br", "cr"))
        if part.strip():
            properties = _child(run, "rPr")
            bold, italic = bold and _on(properties, "b"), italic and _on(properties, "i")
        text.append(part)
    line = " ".join("".join(text).split())
    properties = _child(element, "pPr")
    style = STYLES.get(_value(_child(properties, "pStyle")).lower(), "")
    alignment = ALIGNMENTS.get(_value(_child(properties, "jc")), "")
    marks = ("b" if line and bold else "") + ("i" if line and italic else "")
    return line, f"{style}|{alignment}|{marks}"


def paragraphs(path: Path, limit: int) -> list[tuple[str, str]]:
    """Every paragraph of a TXT or DOCX in order, empty ones included, with its format. Refuses more than `limit`
    characters. Table cells come out as paragraphs; pictures, headers and notes are left out."""
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise JobFailed("input_too_large")
    try:
        if path.suffix.lower() == ".txt":
            data = path.read_bytes()
            if len(data) > limit * 4 + 4:
                raise JobFailed("input_too_large")
            encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            found = [(line.strip(), "||") for line in data.decode(encoding, errors="replace").splitlines()]
        elif path.suffix.lower() == ".docx":
            archive = _Archive(path)
            with archive.source:
                root = archive.xml("word/document.xml")
            found = [_formatted(item) for item in root.iter() if _local(item) == "p"]
        else:
            raise JobFailed("unsupported_type")
    except (JobFailed, MemoryError):
        raise
    except Exception as error:
        raise JobFailed("unreadable_document") from error
    if sum(len(line) + 1 for line, _ in found) > limit:
        raise JobFailed("input_too_large")
    if not any(line for line, _ in found):
        raise JobFailed("no_text")
    return found


def run(params: dict[str, Any], workdir: Path, report: Callable[[int], None]) -> dict[str, Any]:
    """Worker entry point: writes result.json into the staging folder."""
    found = read_text(Path(params["inputs"][0]))
    encoded = json.dumps(found, ensure_ascii=False).encode("utf-8", errors="replace")
    (Path(params["staging"]) / "result.json").write_bytes(encoded)
    return {}
