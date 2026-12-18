"""TEST-PDFX-*: a working copy saved as PDF by the restricted headless engine. Synthetic files only."""

from pathlib import Path

import docx
import pytest
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from test_engine_real import ENGINE

from core.document_access import AccessError
from core.private_dirs import ensure_private_directory
from engine.netguard import NetworkProtection
from engine.service import EngineService, SessionProblem

needs_engine = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")


class Guard:
    def __init__(self, protected: bool = True) -> None:
        self.protected = protected

    def status(self, refresh: bool = False) -> NetworkProtection:
        return NetworkProtection("protected" if self.protected else "missing")


def service(tmp_path: Path, protected: bool = True) -> EngineService:
    made = EngineService(
        ENGINE, ensure_private_directory(tmp_path / "profiles"), ensure_private_directory(tmp_path / "temp"),
        network_guard=Guard(protected),  # type: ignore[arg-type]
    )
    made.opening_enabled = True  # only tests, with documents they generate themselves
    return made


def letter(tmp_path: Path) -> Path:
    source = ensure_private_directory(tmp_path / "user") / "letter.docx"
    document = docx.Document()
    document.add_paragraph("A letter for export. नमस्ते")
    document.save(str(source))
    return source


@needs_engine
def test_a_working_copy_becomes_a_new_pdf_and_nothing_else_changes(tmp_path: Path) -> None:
    """TEST-PDFX-01: real LibreOffice. The original and the copy are only read; no work folder is left behind."""
    subject = service(tmp_path)
    source = letter(tmp_path)
    original = source.read_bytes()
    session = subject.workcopies.open(source)
    copy = subject.workcopies.copy_path(session)
    held = copy.read_bytes()
    target = tmp_path / "user" / "letter.pdf"
    assert subject.export_session_pdf(session, target) == target
    data = target.read_bytes()
    assert data.startswith(b"%PDF-") and len(data) > 1500
    assert source.read_bytes() == original and copy.read_bytes() == held
    assert not list((tmp_path / "temp").glob("job-*"))
    with pytest.raises(AccessError) as refused:
        subject.export_session_pdf(session, target)
    assert refused.value.code == "target_exists" and target.read_bytes() == data


@pytest.mark.parametrize(("opening", "protected", "code"), [
    (False, True, "opening_disabled"), (True, False, "network_protection_missing"),
])
def test_the_opening_and_network_gates_apply_to_export(
    tmp_path: Path, opening: bool, protected: bool, code: str,
) -> None:
    """TEST-PDFX-02"""
    subject = service(tmp_path, protected)
    session = subject.workcopies.open(letter(tmp_path))
    subject.opening_enabled = opening
    with pytest.raises(AccessError) as refused:
        subject.export_session_pdf(session, tmp_path / "user" / "no.pdf")
    assert refused.value.code == code and not (tmp_path / "user" / "no.pdf").exists()


def test_a_file_with_charts_is_not_exported_without_them(tmp_path: Path) -> None:
    """TEST-PDFX-03: the headless profile does not load charts, so the export is refused and says why."""
    subject = service(tmp_path)
    source = ensure_private_directory(tmp_path / "user") / "chart.xlsx"
    book = Workbook()
    for row in (("A", "B"), (1, 30), (2, 10)):
        book.active.append(row)
    chart = BarChart()
    chart.add_data(Reference(book.active, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    book.active.add_chart(chart, "D2")
    book.save(str(source))
    session = subject.workcopies.open(source)
    with pytest.raises(SessionProblem) as refused:
        subject.export_session_pdf(session, tmp_path / "user" / "chart.pdf")
    assert refused.value.code == "pdf_would_lose_charts"
    assert not (tmp_path / "user" / "chart.pdf").exists()
