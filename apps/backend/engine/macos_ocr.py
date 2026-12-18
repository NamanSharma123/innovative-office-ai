"""Tesseract's C ABI keeps recognition inside the same no-child parser sandbox."""

import ctypes as c
from pathlib import Path

from jobs.registry import JobFailed

LIBRARY = "libtesseract.5.dylib"


def read(program: Path, models: Path, language: str, candidate: Path, columns: bool) -> tuple[str, str]:
    from PIL import Image

    lib = c.CDLL(str(program / LIBRARY))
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
