"""What the live editor needs from the Windows window: printing, full screen, and the question before closing.

A PDF is never read in this process. The parser's container turns one page at a time into plain pixels, and only those
reach the printer.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.logging_config import log_event

logger = logging.getLogger("ioai.print")

AGENT = "InnovativeOfficeAI-WebView2/1.0"
_WARNING, _OK_CANCEL, _CANCEL_FIRST, _OK = 0x30, 0x1, 0x100, 1
MAX_PAGES = 100


def available() -> bool:
    """Only then does the page show the live editor; otherwise Windows keeps the LibreOffice editor it has."""
    from engine import mac_documents

    return sys.platform == "win32" and mac_documents.available()


def ask(handle: int, text: str) -> bool:
    flags = _WARNING | _OK_CANCEL | _CANCEL_FIRST
    return bool(ctypes.WinDLL("user32").MessageBoxW(  # type: ignore[attr-defined,unused-ignore]
        ctypes.c_void_p(handle), text, "Innovative Office AI", flags) == _OK)


def may_close(handle: int, question: Callable[[int, str], bool]) -> bool:
    from engine import mac_live

    count = mac_live.unsaved()
    if not count:
        return True
    text = "A document has unsaved changes." if count == 1 else f"{count} documents have unsaved changes."
    return question(handle, f"{text}\n\nChoose OK to quit without saving, or Cancel to go back and use Save As. "
                            "Changes that were autosaved can be restored from Recovery.")


def choose_printer(window: Any, document: Any, pages: int) -> bool:
    """The system's own print dialog, over the application's window."""
    from System.Windows.Forms import DialogResult, PrintDialog

    dialog = PrintDialog()
    try:
        dialog.UseEXDialog = True
        dialog.AllowSomePages = True
        document.PrinterSettings.MinimumPage, document.PrinterSettings.MaximumPage = 1, pages
        document.PrinterSettings.FromPage, document.PrinterSettings.ToPage = 1, pages
        dialog.Document = document
        return bool(dialog.ShowDialog(window.native) == DialogResult.OK)
    finally:
        dialog.Dispose()


def wanted_pages(settings: Any, pages: int) -> list[int]:
    from System.Drawing.Printing import PrintRange

    if settings.PrintRange != PrintRange.SomePages:
        return list(range(1, pages + 1))
    return list(range(max(1, settings.FromPage), min(pages, settings.ToPage) + 1))


def fit(width: int, height: int, across: int, down: int) -> tuple[int, int, int, int]:
    """The whole page, as large as the paper allows, in its middle."""
    scale = min(across / width, down / height)
    wide, high = round(width * scale), round(height * scale)
    return (across - wide) // 2, (down - high) // 2, wide, high


def draw(graphics: Any, paper: Any, page: dict[str, Any]) -> None:
    from System import IntPtr
    from System.Drawing import Bitmap, Rectangle
    from System.Drawing.Imaging import PixelFormat

    pixels = ctypes.create_string_buffer(page["pixels"], len(page["pixels"]))
    bitmap = Bitmap(page["width"], page["height"], page["stride"], PixelFormat.Format24bppRgb,
                    IntPtr(ctypes.addressof(pixels)))
    try:
        graphics.DrawImage(bitmap, Rectangle(*fit(page["width"], page["height"], paper.Width, paper.Height)))
    finally:
        bitmap.Dispose()  # before the memory it looks at goes


def print_file(window: Any, service: Any, source: Path) -> None:
    from System.Drawing.Printing import PrintDocument, StandardPrintController

    count = int(service.look(source)["pages"])
    if not 1 <= count <= MAX_PAGES:
        raise ValueError("too many pages to print")
    document = PrintDocument()
    try:
        document.DocumentName = "Innovative Office AI"
        document.PrintController = StandardPrintController()
        if not _on_window(window, lambda: choose_printer(window, document, count)):
            return
        left = wanted_pages(document.PrinterSettings, count)
        if not left:
            return
        ready: dict[str, Any] = {}

        def prepare(_: Any, event: Any) -> None:
            ready.update(service.pixels(source, left[0]))
            event.PageSettings.Landscape = ready["width"] > ready["height"]

        def page(_: Any, event: Any) -> None:
            event.Graphics.TranslateTransform(-event.PageSettings.HardMarginX, -event.PageSettings.HardMarginY)
            draw(event.Graphics, event.PageBounds, ready)
            left.pop(0)
            event.HasMorePages = bool(left)

        document.QueryPageSettings += prepare
        document.PrintPage += page
        document.Print()
    finally:
        document.Dispose()


def _on_window(window: Any, work: Callable[[], bool]) -> bool:
    """Windows shows a dialog only from the window's own thread."""
    from System import Func, Type

    answer: list[bool] = []
    window.native.Invoke(Func[Type](lambda: answer.append(work())))
    return answer == [True]


def connect(window: Any) -> None:
    from core import document_views
    from engine import mac_live, pdf_views

    def show(source: Path) -> None:
        try:
            print_file(window, pdf_views._service, source)
        except Exception:
            log_event(logger, "print_failed", logging.ERROR, exc_info=True)
        finally:
            source.unlink(missing_ok=True)
            document_views.dialog_lock.release()

    def queue_print(payload: bytes) -> bool:
        service = pdf_views._service
        if service is None or not service.enabled or not document_views.dialog_lock.acquire(blocking=False):
            return False
        source: Path | None = None
        try:
            # The application's private folder, set for this process when its storage opened.
            with tempfile.NamedTemporaryFile(prefix="print-", suffix=".pdf", delete=False) as handle:
                source = Path(handle.name)
                handle.write(payload)
            threading.Thread(target=show, args=(source,), daemon=True).start()
        except (OSError, RuntimeError):
            if source is not None:
                source.unlink(missing_ok=True)
            document_views.dialog_lock.release()
            return False
        return True

    def closing() -> bool:
        native = window.native
        return may_close(int(native.Handle.ToInt64()) if native is not None else 0, ask)

    mac_live.print_pdf = pdf_views.print_pdf = queue_print
    mac_live.toggle_fullscreen = window.toggle_fullscreen
    window.events.closing += closing
