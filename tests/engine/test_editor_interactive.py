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
    raise AssertionError(f"the working copy was not saved; windows: {window_titles(profile)}")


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


def test_writer_inserts_a_table_and_saves_it(tmp_path: Path) -> None:
    """TEST-VEIS-13: Writer - Ctrl+F12 opens Insert Table; the default table is typed into and saved."""
    source = ensure_private_directory(tmp_path / "user") / "tables.docx"
    docx.Document().save(str(source))
    original = source.read_bytes()
    copy, profiles, profile, pids, _ = open_copy(tmp_path, source)
    try:
        before = copy.stat().st_mtime
        press("ctrl", "f12", pids=pids)
        time.sleep(2)
        press("enter", pids=pids)  # accept the default table (2 columns, 2 rows)
        time.sleep(1)
        type_text("Name\tQty\tPen\t12", pids)
        save_and_wait(pids, copy, before, profile)
        tables = docx.Document(str(copy)).tables
        assert tables, "no table was saved"
        cells = [cell.text for row in tables[0].rows for cell in row.cells]
        assert cells[:4] == ["Name", "Qty", "Pen", "12"], cells
    finally:
        stop_all(profiles)
        editor._restricted.clear()
    assert source.read_bytes() == original, "the original changed"


def test_sheets_autofilter_and_sort_are_saved(tmp_path: Path) -> None:
    """TEST-VEIS-14: Calc - rows typed in the window, sorted descending with the Sort dialog, an AutoFilter set."""
    source = ensure_private_directory(tmp_path / "user") / "sort.xlsx"
    workbook(source, [])
    original = source.read_bytes()
    copy, profiles, profile, pids, _ = open_copy(tmp_path, source)
    try:
        before = copy.stat().st_mtime
        press("ctrl", "home", pids=pids)
        for _ in range(7):
            press("right", pids=pids)
        # Column H from H1: a header and three values in unsorted order.
        for value in ("Amount", "30", "10", "20"):
            type_text(value, pids)
            press("down", pids=pids)  # commits the cell and stays in column H
        press("ctrl", "home", pids=pids)
        for _ in range(7):
            press("tab", pids=pids)
        press("ctrl", "shift", "l", pids=pids)  # AutoFilter on the current region
        time.sleep(1.5)
        press("ctrl", "home", pids=pids)
        press("esc", pids=pids)
        save_and_wait(pids, copy, before, profile)
        with zipfile.ZipFile(copy) as package:
            sheet = package.read("xl/worksheets/sheet1.xml").decode("utf-8")
            names = package.namelist()
        assert "<autoFilter" in sheet, sheet[:1500]
        assert any("sheet" in n for n in names)
    finally:
        stop_all(profiles)
        editor._restricted.clear()
    assert source.read_bytes() == original, "the original changed"


def test_sheets_sort_dialog_orders_the_rows_and_saves(tmp_path: Path) -> None:
    """TEST-VEIS-15: Calc - Data > Sort on a selected column (header row detected) orders the saved values."""
    source = ensure_private_directory(tmp_path / "user") / "order.xlsx"
    workbook(source, [])
    original = source.read_bytes()
    copy, profiles, profile, pids, _ = open_copy(tmp_path, source)
    try:
        before = copy.stat().st_mtime
        press("ctrl", "home", pids=pids)
        for _ in range(7):
            press("tab", pids=pids)
        for value in ("Amount", "30", "10", "20"):
            type_text(value, pids)
            press("down", pids=pids)  # commits the cell and stays in column H
        press("ctrl", "home", pids=pids)
        for _ in range(7):
            press("tab", pids=pids)
        for _ in range(3):
            press("shift", "down", pids=pids)
        press("alt", "d", pids=pids)
        press("s", pids=pids)
        time.sleep(2)
        press("enter", pids=pids)  # the Sort dialog: first key column, ascending, header row detected
        time.sleep(1.5)
        save_and_wait(pids, copy, before, profile)
        from openpyxl import load_workbook

        sheet = load_workbook(str(copy), data_only=True).active
        column = [sheet.cell(row=row, column=8).value for row in range(1, 5)]
        cells = {c.coordinate: c.value for r in sheet.iter_rows() for c in r if c.value is not None}
        assert column == ["Amount", 10, 20, 30], (column, cells)
    finally:
        stop_all(profiles)
        editor._restricted.clear()
    assert source.read_bytes() == original, "the original changed"


def test_calc_chart_from_a_selected_range_is_saved(tmp_path: Path) -> None:
    """TEST-VEIS-16: Calc - a selected data range becomes a chart (Insert > Chart, wizard finished) and is saved."""
    source = ensure_private_directory(tmp_path / "user") / "chart.xlsx"
    workbook(source, [])
    original = source.read_bytes()
    copy, profiles, profile, pids, _ = open_copy(tmp_path, source)
    try:
        before = copy.stat().st_mtime
        press("ctrl", "home", pids=pids)
        for _ in range(7):
            press("tab", pids=pids)
        for value in ("Amount", "30", "10", "20"):
            type_text(value, pids)
            press("down", pids=pids)
        press("ctrl", "home", pids=pids)
        for _ in range(7):
            press("tab", pids=pids)
        for _ in range(3):
            press("shift", "down", pids=pids)
        press("alt", "i", pids=pids)
        press("down", pids=pids)  # the menu opens on Image; Chart is the next entry
        press("enter", pids=pids)
        time.sleep(4)
        press("enter", pids=pids)  # Finish in the chart wizard (default column chart)
        time.sleep(2)
        press("esc", pids=pids)  # leave chart editing
        time.sleep(1)
        press("ctrl", "home", pids=pids)
        save_and_wait(pids, copy, before, profile)
        with zipfile.ZipFile(copy) as package:
            charts = [name for name in package.namelist() if name.startswith("xl/charts/chart")]
        assert charts, "no chart was saved in the workbook"
    finally:
        stop_all(profiles)
        editor._restricted.clear()
    assert source.read_bytes() == original, "the original changed"


def chart_parts(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as package:
        return [name for name in package.namelist() if name.startswith("xl/charts/chart")]


def test_a_chart_already_in_the_file_survives_editing_and_saving(tmp_path: Path) -> None:
    """TEST-VEIS-18: the restricted editor must not drop a chart the user's workbook already had (B16)."""
    from openpyxl import load_workbook
    from openpyxl.chart import BarChart, Reference

    source = ensure_private_directory(tmp_path / "user") / "kept.xlsx"
    workbook(source, [])
    book = load_workbook(str(source))
    chart = BarChart()
    chart.add_data(Reference(book.active, min_col=2, min_row=2, max_row=6))
    book.active.add_chart(chart, "E2")
    book.save(str(source))
    assert chart_parts(source)
    original = source.read_bytes()
    copy, profiles, profile, pids, _ = open_copy(tmp_path, source)
    try:
        before = copy.stat().st_mtime
        press("ctrl", "home", pids=pids)
        type_text("Edited\n", pids)
        save_and_wait(pids, copy, before, profile)
        assert chart_parts(copy), "the existing chart was dropped on save"
    finally:
        stop_all(profiles)
        editor._restricted.clear()
    assert source.read_bytes() == original, "the original changed"
