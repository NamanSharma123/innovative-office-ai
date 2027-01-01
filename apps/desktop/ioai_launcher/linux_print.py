"""Printing on Ubuntu, with the desktop's own print dialog. Its "Print to File" works without a printer."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from ioai_launcher import printing


def surface(page: dict[str, Any]) -> Any:
    """Cairo wants four bytes for each dot."""
    import cairo
    from PIL import Image

    size = (page["width"], page["height"])
    picture = Image.frombytes("RGB", size, page["pixels"], "raw", "BGR", page["stride"])
    dots = bytearray(picture.tobytes("raw", "BGRX"))
    return cairo.ImageSurface.create_for_data(dots, cairo.FORMAT_RGB24, *size, size[0] * 4)


def operation(gtk: Any, service: Any, source: Path, pages: int) -> Any:
    """One print job that asks the sandbox for each page when its turn comes."""
    job = gtk.PrintOperation()
    job.set_job_name("Innovative Office AI")
    job.set_n_pages(pages)
    job.set_use_full_page(True)
    job.set_embed_page_setup(True)
    ready: dict[int, dict[str, Any]] = {}

    def page_of(number: int) -> dict[str, Any]:
        if number not in ready:
            ready.clear()
            ready[number] = service.pixels(source, number + 1)
        return ready[number]

    def guarded(job: Any, work: Any) -> None:
        try:
            work()
        except Exception as error:
            # GTK would go on and print an empty page.
            failed.append(error)
            job.cancel()

    def turn(job: Any, _: Any, number: int, setup: Any) -> None:
        def work() -> None:
            page = page_of(number)
            if page["width"] > page["height"]:
                setup.set_orientation(gtk.PageOrientation.LANDSCAPE)

        guarded(job, work)

    def draw(job: Any, context: Any, number: int) -> None:
        def work() -> None:
            page = page_of(number)
            left, top, wide, _ = printing.fit(
                page["width"], page["height"], int(context.get_width()), int(context.get_height()))
            drawing = context.get_cairo_context()
            drawing.translate(left, top)
            drawing.scale(wide / page["width"], wide / page["width"])
            drawing.set_source_surface(surface(page), 0, 0)
            drawing.paint()

        guarded(job, work)

    failed: list[Exception] = []
    job.failed = failed
    job.connect("request-page-setup", turn)
    job.connect("draw-page", draw)
    return job


def run(gtk: Any, job: Any, parent: Any) -> None:
    job.run(gtk.PrintOperationAction.PRINT_DIALOG, parent)


def print_file(gtk: Any, glib: Any, parent: Any, service: Any, source: Path) -> None:
    pages = printing.page_count(service, source)
    done = threading.Event()
    failed: list[Exception] = []

    def show() -> bool:
        """GTK shows a dialog only from its own thread."""
        try:
            job = operation(gtk, service, source, pages)
            run(gtk, job, parent())
            failed.extend(job.failed)
        except Exception as error:
            failed.append(error)
        finally:
            done.set()
        return False

    glib.idle_add(show)
    done.wait()
    if failed:
        raise failed[0]
