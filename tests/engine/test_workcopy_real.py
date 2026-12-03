"""Working copies with the REAL LibreOffice: edit the copy, 'restart', recover, save back, verify independently.

What this proves: edits that LibreOffice saved into the working copy survive an application restart and reach the
original only through the explicit, checked save-back. What it does NOT prove: recovery of edits that were never saved
in LibreOffice (its own AutoRecovery data could not be produced under automation; see docs/progress.md).
"""

import zipfile
from pathlib import Path

import docx
import openpyxl
import pytest
from pptx import Presentation
from test_engine_real import ENGINE, HINDI, fixture, new_workdir
from test_validator_macros import macro_files  # noqa: F401 - a fixture

from core.private_dirs import ensure_private_directory
from engine.profile import SETTINGS
from engine.workcopy import SessionError, WorkCopies

pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")
KIND = {".docx": "writer", ".xlsx": "sheets", ".pptx": "slides", ".ods": "sheets", ".odt": "writer", ".odp": "slides"}


def make(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".docx":
        document = docx.Document()
        document.add_paragraph("original")
        document.save(str(path))
    elif path.suffix == ".xlsx":
        book = openpyxl.Workbook()
        book.worksheets[0]["A1"] = 1
        book.save(path)
    else:
        Presentation().save(str(path))
    return path


def lo_edit(work: Path, document: Path) -> None:
    outcome = fixture(work, "edit_save_reopen", SETTINGS, path=str(document), kind=KIND[document.suffix], text=HINDI)
    assert outcome["saved"] is True


def read_back(path: Path) -> str:
    if path.suffix == ".docx":
        return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    if path.suffix == ".xlsx":
        sheet = openpyxl.load_workbook(path).worksheets[0]
        return f"{sheet['B1'].value}|{sheet['A3'].value}"
    deck = Presentation(str(path))
    return "".join(shape.text_frame.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)


@pytest.mark.parametrize("suffix", [".docx", ".xlsx", ".pptx"])
def test_edits_saved_by_libreoffice_survive_a_restart_and_reach_the_original_only_on_save_back(
    tmp_path: Path, suffix: str
) -> None:
    """TEST-WC-50"""
    original = make(tmp_path / "user" / f"report{suffix}")
    first = original.read_bytes()
    copies = WorkCopies(tmp_path / "workcopies")
    session = copies.open(original)
    lo_edit(ensure_private_directory(tmp_path / "lo"), copies.copy_path(session))
    assert original.read_bytes() == first, "LibreOffice worked on the copy; the original is untouched"
    restarted = WorkCopies(copies.root)
    assert [(s.id, s.state) for s in restarted.list()] == [(session, "edited")]
    assert restarted.save_back(session) == "saved"
    assert original.read_bytes() != first and HINDI in read_back(original)
    assert [b.read_bytes() for b in (copies.root / session / "backups").iterdir()] == [first]
    assert restarted.summary(session).state == "clean"


def test_a_macro_document_edited_by_libreoffice_saves_back_with_its_macros_intact(
    tmp_path: Path, macro_files: Path  # noqa: F811
) -> None:
    """TEST-WC-51 (addendum 001): real LibreOffice output passes the byte-identical macro guard."""
    original = ensure_private_directory(tmp_path / "user") / "book.ods"
    original.write_bytes((macro_files / "macro.ods").read_bytes())
    copies = WorkCopies(tmp_path / "workcopies")
    session = copies.open(original)
    assert copies.summary(session).macros_bearing
    lo_edit(ensure_private_directory(tmp_path / "lo"), copies.copy_path(session))
    assert copies.save_back(session) == "saved"
    with zipfile.ZipFile(original) as archive:
        assert "Basic/Standard/Module1.xml" in archive.namelist()
    assert copies.macro_inventory(session)["bearing"] is True


def test_a_conflict_is_detected_when_the_original_changes_while_libreoffice_has_the_copy(tmp_path: Path) -> None:
    """TEST-WC-52"""
    original = make(tmp_path / "user" / "report.docx")
    copies = WorkCopies(tmp_path / "workcopies")
    session = copies.open(original)
    lo_edit(ensure_private_directory(tmp_path / "lo"), copies.copy_path(session))
    other = docx.Document()
    other.add_paragraph("theirs")
    other.save(str(original))
    theirs = original.read_bytes()
    with pytest.raises(SessionError) as refused:
        copies.save_back(session)
    assert refused.value.code == "original_changed" and original.read_bytes() == theirs
    assert copies.summary(session).state == "conflict"
    saved = copies.save_as(session, tmp_path / "user" / "mine.docx")
    assert HINDI in read_back(saved) and original.read_bytes() == theirs


def test_a_headless_load_of_hindi_text_does_not_crash_the_engine(tmp_path: Path) -> None:
    """TEST-ENG-12: a non-hidden load in a headless engine crashed soffice.bin in most runs, so repeat it."""
    made = new_workdir(tmp_path, "made")
    fixture(made, "make_odf_documents", SETTINGS, folder=str(made), text=HINDI)
    for attempt in range(6):
        work = new_workdir(tmp_path, f"run{attempt}")
        document = work / "doc.ods"
        document.write_bytes((made / "real.ods").read_bytes())
        outcome = fixture(work, "edit_save_reopen", SETTINGS, path=str(document), kind="sheets", text="added")
        assert outcome["saved"] is True and outcome["text"] == "added"
