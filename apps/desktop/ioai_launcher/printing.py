"""What printing has in common on Windows and Ubuntu.

A PDF is never read in this process. The parser's sandbox turns one page at a time into plain pixels, and only those
reach the printer.
"""

from __future__ import annotations

import logging
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.logging_config import log_event

logger = logging.getLogger("ioai.print")
MAX_PAGES = 100


def fit(width: int, height: int, across: int, down: int) -> tuple[int, int, int, int]:
    """The whole page, as large as the paper allows, in its middle."""
    scale = min(across / width, down / height)
    wide, high = round(width * scale), round(height * scale)
    return (across - wide) // 2, (down - high) // 2, wide, high


def page_count(service: Any, source: Path) -> int:
    count = int(service.look(source)["pages"])
    if not 1 <= count <= MAX_PAGES:
        raise ValueError("too many pages to print")
    return count


def queue(work: Callable[[Any, Path], None]) -> Callable[[bytes], bool]:
    """The application's answer to Print: `work` gets the PDF as a private file, on a thread of its own. One dialog at a
    time, and never without the parser's sandbox."""
    from core import document_views
    from engine import pdf_views

    def show(service: Any, source: Path) -> None:
        try:
            work(service, source)
        except Exception:
            log_event(logger, "print_failed", logging.ERROR, exc_info=True)
        finally:
            source.unlink(missing_ok=True)
            document_views.dialog_lock.release()

    def begin(payload: bytes) -> bool:
        service = pdf_views._service
        if service is None or not service.enabled or not document_views.dialog_lock.acquire(blocking=False):
            return False
        source: Path | None = None
        try:
            # The application's private folder, set for this process when its storage opened.
            with tempfile.NamedTemporaryFile(prefix="print-", suffix=".pdf", delete=False) as handle:
                source = Path(handle.name)
                handle.write(payload)
            threading.Thread(target=show, args=(service, source), daemon=True).start()
        except (OSError, RuntimeError):
            if source is not None:
                source.unlink(missing_ok=True)
            document_views.dialog_lock.release()
            return False
        return True

    return begin
