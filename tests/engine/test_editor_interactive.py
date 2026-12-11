"""TEST-VEIS-10..: a person's keyboard in the REAL restricted editor window. Real LibreOffice, synthetic documents.

Opt-in: it takes the keyboard for several seconds, so it runs only with IOAI_INTERACTIVE_TESTS=1 (otherwise NOT RUN).
The input is real operating-system keyboard input into the real window, sent only while that window has the focus.
What is checked is the file the restricted editor saved in its private working copy, read back with an independent
library, and that the original was not touched.
"""

import os
import sys
import time
import zipfile
from pathlib import Path

import docx
import pytest
from editor_probe import processes_under, stop_all, window_titles
from test_formulas_engine import workbook
from ui_input import focus, press, type_text, window_of

from core.private_dirs import ensure_private_directory
from engine import editor
from engine.detect import detect
from engine.editor import launch_restricted_editor
from engine.workcopy import WorkCopies

ENGINE = detect()
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or ENGINE.state != "available" or os.environ.get("IOAI_INTERACTIVE_TESTS") != "1",
    reason="NOT RUN: needs LibreOffice on Windows and IOAI_INTERACTIVE_TESTS=1 (takes the keyboard for a few seconds)",
)


def open_copy(tmp_path: Path, source: Path) -> tuple[Path, Path, Path, set[int], int]:
    copies = WorkCopies(ensure_private_directory(tmp_path / "copies"))
    session = copies.open(source)
    pids: set[int] = set()
    copy = copies.copy_path(session)
    profiles = ensure_private_directory(tmp_path / "profiles")
    launch_restricted_editor(ENGINE, profiles, copy)
    _, profile = editor._restricted[-1]
    deadline = time.monotonic() + 90
    handle = None
    while time.monotonic() < deadline and handle is None:
        pids = {process.pid for process in processes_under(profile)}
        handle = window_of(pids, copy.name)
        time.sleep(0.5)
    assert handle, "the document window never appeared"
    time.sleep(2)  # let the first paint finish
    assert focus(handle, pids), "the window could not be given the focus (NOT RUN, nothing was typed)"
    return copy, profiles, profile, pids, handle


def save_and_wait(pids: set[int], copy: Path, before: float, profile: Path) -> None:
    """Ctrl+S and wait for the file. The product profile asks no "non-standard file format" question, so no window
    other than the document's may appear (a question left open would be a failure, not something to answer)."""
    press("ctrl", "s", pids=pids)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        assert "" not in window_titles(profile), "an unexpected question window appeared"
        if copy.stat().st_mtime > before:
            time.sleep(1)
            return
        time.sleep(0.3)
    raise AssertionError("the working copy was not saved")


def test_typing_english_and_hindi_formatting_and_saving_in_writer(tmp_path: Path) -> None:
    """TEST-VEIS-10: typed text (English and Hindi), bold, a new paragraph and Ctrl+S reach the working copy."""
    source = ensure_private_directory(tmp_path / "user") / "original.docx"
    docx.Document().save(str(source))
    original = source.read_bytes()
    copy, profiles, profile, pids, _ = open_copy(tmp_path, source)
    try:
        before = copy.stat().st_mtime
        type_text("Typed by a person in the restricted editor", pids)
        press("enter", pids=pids)
        press("ctrl", "b", pids=pids)
        type_text("Bold line", pids)
        press("ctrl", "b", pids=pids)
        press("enter", pids=pids)
        type_text("नमस्ते दुनिया", pids)
        save_and_wait(pids, copy, before, profile)
        paragraphs = [paragraph.text for paragraph in docx.Document(str(copy)).paragraphs]
        assert "Typed by a person in the restricted editor" in paragraphs, paragraphs
        assert "नमस्ते दुनिया" in paragraphs, paragraphs
        saved = docx.Document(str(copy))
        bold = [run.bold for paragraph in saved.paragraphs for run in paragraph.runs if "Bold" in run.text]
        assert bold and all(bold), "the bold formatting was not saved"
    finally:
        stop_all(profiles)
        editor._restricted.clear()
    assert source.read_bytes() == original, "the original changed"


def test_typing_cells_and_a_formula_and_saving_in_sheets(tmp_path: Path) -> None:
    """TEST-VEIS-11: cell entry, a formula and Ctrl+S: the saved sheet holds the values and the formula."""
    source = ensure_private_directory(tmp_path / "user") / "book.xlsx"
    workbook(source, [])
    original = source.read_bytes()
    copy, profiles, profile, pids, _ = open_copy(tmp_path, source)
    try:
        before = copy.stat().st_mtime
        # Past the sample rows, in column H, so that the test does not depend on what the blank sheet holds.
        press("ctrl", "home", pids=pids)
        for _ in range(7):
            press("tab", pids=pids)
        type_text("10\t20\t=SUM(H1:I1)\n", pids)
        save_and_wait(pids, copy, before, profile)
        with zipfile.ZipFile(copy) as package:
            sheet = package.read("xl/worksheets/sheet1.xml").decode("utf-8")
        assert "SUM(H1:I1)" in sheet and "<v>30</v>" in sheet, sheet[sheet.index('<sheetData>'):][:1800]
    finally:
        stop_all(profiles)
        editor._restricted.clear()
    assert source.read_bytes() == original, "the original changed"


def reopen(tmp_path: Path, copy: Path) -> tuple[Path, set[int], int]:
    """Starts the restricted editor again on the same working copy (as after closing and coming back)."""
    profiles = ensure_private_directory(tmp_path / "profiles-again")
    launch_restricted_editor(ENGINE, profiles, copy)
    _, profile = editor._restricted[-1]
    deadline = time.monotonic() + 90
    handle, pids = None, set()
    while time.monotonic() < deadline and handle is None:
        pids = {process.pid for process in processes_under(profile)}
        handle = window_of(pids, copy.name)
        time.sleep(0.5)
    assert handle, "the reopened document window never appeared"
    time.sleep(2)
    assert focus(handle, pids), "the window could not be given the focus (NOT RUN, nothing was typed)"
    return profiles, pids, handle


def test_slides_new_slide_save_reopen_and_export_to_pdf(tmp_path: Path) -> None:
    """TEST-VEIS-12: Impress - a new slide with a typed title is saved, the copy is reopened, then exported to PDF."""
    from pptx import Presentation

    source = ensure_private_directory(tmp_path / "user") / "deck.pptx"
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Start"
    deck.save(str(source))
    original = source.read_bytes()
    copy, profiles, profile, pids, _ = open_copy(tmp_path, source)
    try:
        before = copy.stat().st_mtime
        press("ctrl", "m", pids=pids)  # a new slide
        time.sleep(1.5)
        press("tab", pids=pids)  # the title placeholder
        press("enter", pids=pids)  # edit its text
        type_text("Slide two title", pids)
        save_and_wait(pids, copy, before, profile)
        titles = [slide.shapes.title.text for slide in Presentation(str(copy)).slides if slide.shapes.title is not None]
        assert titles == ["Start", "Slide two title"], titles
    finally:
        stop_all(profiles)
        editor._restricted.clear()

    again, pids, _ = reopen(tmp_path, copy)
    again_profile = editor._restricted[-1][1]
    try:
        # The reopened window shows the saved deck; export it with File > Export As > Export Directly as PDF.
        press("alt", "f", pids=pids)
        press("e", pids=pids)
        press("down", pids=pids)
        press("enter", pids=pids)
        pdf = copy.with_suffix(".pdf")
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline and not pdf.exists():
            titles = window_titles(again_profile)
            if "Location is not available" in titles:
                # The dialog's side list tries the user's Desktop, which the restricted editor may not enter.
                time.sleep(0.5)
                press("enter", pids=pids)
            elif "Export" in titles:
                time.sleep(1)
                press("enter", pids=pids)  # the working folder and the file name are already filled in: save
            time.sleep(1)
        assert pdf.exists(), "no PDF was written"
        time.sleep(1)
        data = pdf.read_bytes()
        assert data.startswith(b"%PDF") and len(data) > 1500, len(data)
    finally:
        stop_all(again)
        editor._restricted.clear()
    assert source.read_bytes() == original, "the original changed"
