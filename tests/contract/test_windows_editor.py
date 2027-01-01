"""What the Windows window does for the live editor, as far as it can be checked on every system."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from core import document_views
from engine import mac_live, mac_spelling, pdf, pdf_views, windows_shell
from engine.pdf_service import PdfService
from ioai_launcher import file_dialogs, linux_print, printing, windows_editor
from jobs.registry import JobFailed

windows = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")


class Event:
    def __init__(self) -> None:
        self.handlers: list[Any] = []

    def __iadd__(self, handler: Any) -> Event:
        self.handlers.append(handler)
        return self


def window() -> Any:
    return SimpleNamespace(native=None, toggle_fullscreen=Mock(), events=SimpleNamespace(closing=Event()))


def test_closing_asks_only_about_unsaved_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    monkeypatch.setattr(mac_live, "_sessions", {})
    assert windows_editor.may_close(0, lambda *_: False)
    monkeypatch.setattr(mac_live, "_sessions", {"a": SimpleNamespace(dirty=True), "b": SimpleNamespace(dirty=False)})
    for answer in (True, False):
        assert windows_editor.may_close(0, lambda _, text, said=answer: asked.append(text) or said) is answer
    assert all(text.startswith("A document has unsaved changes.") for text in asked) and len(asked) == 2


def test_the_page_keeps_its_shape_on_any_paper() -> None:
    assert printing.fit(1000, 2000, 800, 1000) == (150, 0, 500, 1000)
    assert printing.fit(2000, 1000, 800, 1000) == (0, 300, 800, 400)


def test_a_print_copy_is_removed_and_the_next_dialog_can_open(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[Path, bytes]] = []
    frame = window()

    def fails(_window: Any, _service: Any, source: Path) -> None:
        seen.append((source, source.read_bytes()))
        raise RuntimeError("no printer")

    monkeypatch.setattr(pdf_views, "_service", SimpleNamespace(enabled=True))
    monkeypatch.setattr(windows_editor, "print_file", fails)
    monkeypatch.setattr(printing.threading, "Thread", lambda target, args, daemon: SimpleNamespace(
        start=lambda: target(*args)))
    windows_editor.connect(frame)
    try:
        assert mac_live.print_pdf is not None and mac_live.print_pdf(b"%PDF-x")
        assert seen[0][1] == b"%PDF-x" and not seen[0][0].exists()
        assert not document_views.dialog_lock.locked()
        with document_views.dialog_lock:
            assert not mac_live.print_pdf(b"%PDF-x")
        monkeypatch.setattr(pdf_views, "_service", SimpleNamespace(enabled=False))
        assert not mac_live.print_pdf(b"%PDF-x")  # never without the parser's container
        assert len(seen) == 1 and mac_live.toggle_fullscreen is frame.toggle_fullscreen
    finally:
        file_dialogs.disconnect()
    assert mac_live.print_pdf is None


@pytest.mark.parametrize(("size", "turned"), [((10, 20), 0), ((20, 10), 1)])
def test_ubuntu_turns_wide_pages_and_stops_at_a_page_that_cannot_be_read(size: tuple[int, int], turned: int) -> None:
    job, setup, handlers = Mock(), Mock(), {}
    job.connect = handlers.__setitem__
    service = Mock()
    service.pixels.return_value = {"width": size[0], "height": size[1]}
    assert linux_print.operation(SimpleNamespace(PrintOperation=lambda: job, PageOrientation=Mock()), service,
                                 Path("a.pdf"), 3) is job
    handlers["request-page-setup"](job, None, 1, setup)
    service.pixels.assert_called_once_with(Path("a.pdf"), 2)
    assert setup.set_orientation.call_count == turned and not job.failed and not job.cancel.called
    service.pixels.side_effect = JobFailed("damaged_pdf")
    handlers["draw-page"](job, Mock(), 2)
    job.cancel.assert_called_once()
    assert len(job.failed) == 1


def test_too_many_pages_are_not_printed() -> None:
    service = Mock()
    for pages in (0, printing.MAX_PAGES + 1):
        service.look.return_value = {"pages": pages}
        with pytest.raises(ValueError, match="too many"):
            printing.page_count(service, Path("a.pdf"))


def test_a_page_becomes_plain_pixels(tmp_path: Path) -> None:
    from pypdf import PdfWriter

    source = tmp_path / "a.pdf"
    writer = PdfWriter()
    writer.add_blank_page(301, 200)
    writer.write(source)
    service = PdfService(tmp_path / "work")
    service.enabled = True
    page = service.pixels(source, 1)
    assert page["width"] == pdf.PRINT_SIDE and page["stride"] % 4 == 0 and page["stride"] >= page["width"] * 3
    assert len(page["pixels"]) == page["stride"] * page["height"]
    assert page["pixels"][:page["width"] * 3] == b"\xff" * (page["width"] * 3)
    with pytest.raises(JobFailed):
        service.pixels(source, 2)


@pytest.mark.parametrize("answer", [
    {"width": 2, "height": 9}, {"width": 0, "height": 1}, {"width": True, "height": 1}, {"width": "2", "height": 1},
    {"width": 10**9, "height": 1}, {},
])
def test_figures_that_do_not_fit_the_pixels_are_refused(
    answer: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = PdfService(tmp_path)
    monkeypatch.setattr(service, "_quick", lambda *_: (answer, b"\0" * 8))
    with pytest.raises(JobFailed):
        service.pixels(tmp_path / "a.pdf", 1)


@windows
def test_windows_spelling_finds_a_mistake_and_offers_the_word() -> None:
    words = mac_spelling.check("This sentense has a mistake and a sentense twice.", "en")
    assert (words[0]["word"], words[0]["count"]) == ("sentense", 2) and len(words) == 1
    assert "sentence" in words[0]["guesses"]


@windows
def test_a_missing_file_is_not_shown(tmp_path: Path) -> None:
    with pytest.raises(OSError, match="cannot be shown"):
        windows_shell.show_in_folder(tmp_path / "gone" / "a.docx")
