"""Text-to-DOCX generation: bounded input, and a check of the output that does not rely on LibreOffice.

The user's text is data: it is inserted literally, so links, fields and formulas in it are not interpreted.
"""

import unicodedata
import zipfile
from pathlib import Path
from xml.parsers import expat

from jobs.registry import JobFailed

MAX_TITLE = 200
MAX_BODY = 20_000
MAX_PARAGRAPHS = 500
MAX_DOCUMENT_XML = 8 * 1024 * 1024
_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
# Characters that LibreOffice writes as elements instead of text.
_ELEMENT_TEXT = {"tab": "\t", "br": "\n", "noBreakHyphen": "‑", "softHyphen": "­"}


class ContentRefused(ValueError):
    pass


def _check_characters(text: str) -> None:
    for character in text:
        # Control characters, lone surrogates and the two code points XML forbids.
        if unicodedata.category(character) in ("Cc", "Cs") or character in "￾￿":
            raise ContentRefused


def normalize_content(title: str, body: str) -> dict[str, object]:
    """Returns {"title", "paragraphs"}. Tabs become spaces and line endings become paragraph breaks."""
    title = title.strip()
    if not title or len(title) > MAX_TITLE or len(body) > MAX_BODY:
        raise ContentRefused
    paragraphs = body.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").split("\n")
    if body == "":
        paragraphs = []
    if len(paragraphs) > MAX_PARAGRAPHS:
        raise ContentRefused
    for text in (title, *paragraphs):
        _check_characters(text)
        # Unicode line and paragraph separators would not survive as the same paragraphs.
        if " " in text or " " in text:
            raise ContentRefused
    return {"title": title, "paragraphs": paragraphs}


def docx_paragraphs(path: Path) -> list[str]:
    """The text of each body paragraph, read straight from the package."""
    paragraphs: list[str] = []
    collecting = False

    def start(name: str, _attributes: dict[str, str]) -> None:
        nonlocal collecting
        namespace, _, local = name.rpartition(" ")
        if namespace != _WORD:
            return
        if local == "p":
            paragraphs.append("")
        elif local == "t":
            collecting = True
        elif local in _ELEMENT_TEXT and paragraphs and local != "tab":
            paragraphs[-1] += _ELEMENT_TEXT[local]

    def end(name: str) -> None:
        nonlocal collecting
        if name == f"{_WORD} t":
            collecting = False

    def text(data: str) -> None:
        if collecting and paragraphs:
            paragraphs[-1] += data

    def refuse(*_: object) -> None:
        raise JobFailed("output_invalid")

    parser = expat.ParserCreate(namespace_separator=" ")
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = text
    parser.StartDoctypeDeclHandler = refuse
    try:
        with zipfile.ZipFile(path) as package:
            info = package.getinfo("word/document.xml")
            if info.file_size > MAX_DOCUMENT_XML:
                raise JobFailed("output_invalid")
            parser.Parse(package.read(info), True)
    except (OSError, KeyError, zipfile.BadZipFile, expat.ExpatError) as error:
        raise JobFailed("output_invalid") from error
    return paragraphs


def check_generated(path: Path, content: dict[str, object]) -> None:
    """The saved file must hold exactly the title and paragraphs that were asked for."""
    body = content["paragraphs"]
    assert isinstance(body, list)  # noqa: S101 - built by normalize_content
    expected = [content["title"], *body]
    found = docx_paragraphs(path)
    # A document with no body still has the title paragraph only; trailing empties are not significant.
    while len(found) > 1 and found[-1] == "":
        found.pop()
    while len(expected) > 1 and expected[-1] == "":
        expected.pop()
    if found != expected:
        raise JobFailed("output_invalid")
