"""Create (product path), then edit, save and reopen real documents in a VISIBLE LibreOffice (TEST-ENG-10).

The edits are made through LibreOffice's own API in a visible instance, not by typing: manual editing is
NOT covered. Saved files are checked with parsers other than LibreOffice. Synthetic content only.
"""

import threading
import time
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import docx
import pytest
from test_engine_real import fixture

from core.private_dirs import ensure_private_directory
from engine.adapter import EXTENSIONS, check_package, create_blank_document
from engine.detect import detect
from engine.profile import SETTINGS

ENGINE = detect()
pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")
HINDI = "सरकारी पत्र — क्षत्रिय, श्रद्धा, ज्ञान २०२६ (Unicode ✓)"


def part(path: Path, prefix: str) -> str:
    with zipfile.ZipFile(path) as package:
        return "".join(package.read(name).decode("utf-8") for name in package.namelist() if name.startswith(prefix))


def slide_text(path: Path) -> str:
    """Joins the text runs of the first slide, read without LibreOffice."""
    with zipfile.ZipFile(path) as package:
        root = ET.fromstring(package.read("ppt/slides/slide1.xml"))  # noqa: S314 - our own test output
    return "".join(node.text or "" for node in root.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}t"))


@pytest.mark.parametrize("kind", ["writer", "sheets", "slides"])
def test_create_edit_save_and_reopen(tmp_path: Path, kind: str) -> None:
    work = ensure_private_directory(tmp_path / "काम")
    output, _ = create_blank_document(
        ENGINE, kind, work, "1" * 32, threading.Event(), time.monotonic() + 150, lambda _: None
    )
    document = work / f"मेरा दस्तावेज़ {kind}{EXTENSIONS[kind]}"
    output.rename(document)
    created = document.read_bytes()
    result: dict[str, Any] = fixture(
        work, "edit_save_reopen", SETTINGS, path=str(document), kind=kind, text=HINDI, visible=True
    )
    assert result["visible"] is True and result["was_modified"] is True and result["saved"] is True
    assert result["text"] == HINDI
    assert document.read_bytes() != created
    check_package(document, kind)
    if kind == "writer":
        assert [paragraph.text for paragraph in docx.Document(str(document)).paragraphs] == [HINDI]
    elif kind == "sheets":
        assert (result["formula"], result["value"], result["recalculated"]) == ("=SUM(A1:A2)*7", 35.0, 91.0)
        sheet = part(document, "xl/worksheets/")
        assert "<f>SUM(A1:A2)*7</f>" in sheet.replace(' aca="false"', "").replace("<f aca=\"false\">", "<f>")
        assert "<v>35</v>" in sheet
        assert HINDI in part(document, "xl/sharedStrings")
    else:
        # PowerPoint markup splits mixed scripts into several text runs.
        assert slide_text(document) == HINDI
    assert list(work.glob(".~lock*")) == []
