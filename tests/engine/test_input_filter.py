"""The editor is told which format to read (review H3), with the real LibreOffice. Windows open briefly.

Synthetic documents in temporary folders only. A wrong filter is the control: it must make LibreOffice fail to show the
document, which proves the option is honoured and the right filters are named.
"""

from pathlib import Path

import docx
import openpyxl
import pytest
from editor_probe import stop_all, wait_for_window
from pptx import Presentation
from test_engine_real import ENGINE, HINDI, fixture
from test_validator_macros import macro_files  # noqa: F401 - a fixture

from core.private_dirs import ensure_private_directory
from engine import editor
from engine.editor import editor_command, launch_editor
from engine.profile import SETTINGS
from engine.service import INPUT_FILTERS

pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")


def test_the_command_carries_the_filter_before_the_document(tmp_path: Path) -> None:
    """TEST-VAL-58"""
    command = editor_command(ENGINE, tmp_path / "p", tmp_path / "a.docx", "MS Word 2007 XML")
    assert command[-2:] == ["--infilter=MS Word 2007 XML", str(tmp_path / "a.docx")]
    assert "--infilter" not in " ".join(editor_command(ENGINE, tmp_path / "p", tmp_path / "a.docx"))


def make_documents(folder: Path) -> dict[str, Path]:
    docx.Document().save(str(folder / "a.docx"))
    openpyxl.Workbook().save(folder / "a.xlsx")
    Presentation().save(str(folder / "a.pptx"))
    fixture(folder, "make_odf_documents", SETTINGS, folder=str(folder), text=HINDI)
    return {suffix: folder / f"a{suffix}" if suffix in (".docx", ".xlsx", ".pptx") else folder / f"real{suffix}"
            for suffix in INPUT_FILTERS if suffix not in (".docm", ".xlsm", ".pptm")}


def show(root: Path, document: Path, input_filter: str, seconds: float) -> bool:
    launch_editor(ENGINE, root, document, input_filter)
    try:
        return wait_for_window(root, document.stem, seconds)
    finally:
        stop_all(root)
        for process, _ in editor._editors:
            process.wait(timeout=20)
        editor._editors.clear()
        for lock in document.parent.glob(".~lock.*#"):
            lock.unlink(missing_ok=True)


def test_every_named_filter_opens_its_format_and_a_wrong_one_does_not(
    tmp_path: Path, macro_files: Path  # noqa: F811
) -> None:
    """TEST-VAL-59: the filter names in INPUT_FILTERS are real (macro formats included), and the option is honoured."""
    work = ensure_private_directory(tmp_path / "docs")
    documents = make_documents(work)
    for suffix in (".docm", ".xlsm", ".pptm"):
        copy = work / f"macro{suffix}"
        copy.write_bytes((macro_files / f"macro{suffix}").read_bytes())
        documents[suffix] = copy
    for suffix, name in INPUT_FILTERS.items():
        root = ensure_private_directory(tmp_path / f"profiles{suffix}")
        assert show(root, documents[suffix], name, 60), f"{suffix}: the named filter did not open the document"
    # Control: the Writer ODF filter on a DOCX must not give a document window.
    root = ensure_private_directory(tmp_path / "wrong")
    assert not show(root, documents[".docx"], "writer8", 15), "a wrong filter still opened: the option was ignored"
