"""Tesseract's C ABI keeps recognition inside the same no-child parser sandbox. Used on macOS and Linux."""

import ctypes as c
import stat
import sys
from pathlib import Path

from jobs.registry import JobFailed

LIBRARY = "libtesseract.5.dylib"
LINUX_LIBRARY = "libtesseract.so.5"
# Where the Debian and Ubuntu packages put the library and, below it, `tessdata`.
LINUX_SYSTEM_LIBRARY = Path("/usr/lib/x86_64-linux-gnu") / LINUX_LIBRARY
LINUX_SYSTEM_PROGRAM = Path("/usr/share/tesseract-ocr/5")


def only_root_can_change(path: Path) -> bool:
    """The real file and every folder above it belong to root and nobody else may write to them."""
    try:
        real = path.resolve(strict=True)
        return all(
            info.st_uid == 0 and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
            for info in (place.stat() for place in (real, *real.parents))
        )
    except (OSError, RuntimeError):
        return False


def find_on_linux(bundled: Path | None) -> Path | None:
    """The folder holding `tessdata`: the copy inside a packaged build, otherwise the system's own package."""
    if bundled is not None and (bundled / "tesseract" / LINUX_LIBRARY).is_file():
        return bundled / "tesseract"
    needed = (LINUX_SYSTEM_LIBRARY, LINUX_SYSTEM_PROGRAM / "tessdata" / "eng.traineddata")
    return LINUX_SYSTEM_PROGRAM if all(only_root_can_change(path) for path in needed) else None


def library(program: Path) -> Path:
    if sys.platform == "darwin":
        return program / LIBRARY
    return LINUX_SYSTEM_LIBRARY if program == LINUX_SYSTEM_PROGRAM else program / LINUX_LIBRARY


def read(program: Path, models: Path, language: str, candidate: Path, columns: bool) -> tuple[str, str]:
    from PIL import Image

    lib = c.CDLL(str(library(program)))
    ptr, string, integer = c.c_void_p, c.c_char_p, c.c_int
    for name, result, args in (
        ("TessBaseAPICreate", ptr, []),
        ("TessBaseAPIDelete", None, [ptr]),
        ("TessBaseAPIInit3", integer, [ptr, string, string]),
        ("TessBaseAPISetPageSegMode", None, [ptr, integer]),
        ("TessBaseAPISetImage", None, [ptr, string, integer, integer, integer, integer]),
        ("TessBaseAPIGetUTF8Text", ptr, [ptr]),
        ("TessBaseAPIGetTsvText", ptr, [ptr, integer]),
        ("TessDeleteText", None, [ptr]),
    ):
        function = getattr(lib, name)
        function.restype, function.argtypes = result, args

    def decode(address: int) -> str:
        if not address:
            raise JobFailed("ocr_failed")
        try:
            return c.string_at(address).decode("utf-8", "replace")
        finally:
            lib.TessDeleteText(address)

    handle = lib.TessBaseAPICreate()
    if not handle:
        raise JobFailed("ocr_failed")
    try:
        if lib.TessBaseAPIInit3(handle, bytes(models), language.encode("ascii")):
            raise JobFailed("language_unavailable")
        lib.TessBaseAPISetPageSegMode(handle, 6 if columns else 3)
        with Image.open(candidate, formats=("PNG",)) as image:
            width, height = image.size
            pixels = image.convert("L").tobytes()
        lib.TessBaseAPISetImage(handle, pixels, width, height, 1, width)
        text = decode(lib.TessBaseAPIGetUTF8Text(handle))
        # Unlike the CLI, the C API omits the TSV header skipped by the shared word parser.
        return text, "\n" + decode(lib.TessBaseAPIGetTsvText(handle, 0))
    finally:
        lib.TessBaseAPIDelete(handle)
