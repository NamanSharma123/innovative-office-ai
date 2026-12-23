"""PDF work done inside the limited worker process: pypdf for structure, PDFium for pages and text, Pillow for images.

PDF and image files are untrusted input to native parsers. The worker's limits (memory, process count, time) are NOT a
sandbox, so the product does not accept user files yet (see engine.pdf_service). Inputs are only read. Outputs go to
the staging folder given by the parent, which publishes them.
"""

import io
import re
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jobs.registry import JobFailed

MAX_INPUT_BYTES = 100 * 1024 * 1024
MAX_TOTAL_BYTES = 200 * 1024 * 1024
MAX_INPUTS = 20
MAX_PAGES = 2_000
MAX_OUTPUT_BYTES = 500 * 1024 * 1024
MAX_ENTRIES = 2_000
MAX_PIXELS = 40_000_000
MAX_TEXT = 5_000_000
PREVIEW_SIDE = 900
PREVIEW_MIN_SIDE, PREVIEW_MAX_SIDE = 120, 2_000   # thumbnail to zoomed page; any claimed page size stays bounded
MAX_QUERY = 100
MAX_HITS = 500
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")
# operation: the suffix of the file it makes.
OUTPUT_SUFFIXES = {
    "merge": ".pdf", "pages": ".pdf", "rotate": ".pdf", "split": ".zip", "images": ".zip", "text": ".txt",
    "from_images": ".pdf", "compress": ".pdf",
}
_RANGE = re.compile(r"(\d{1,5})(?:\s*-\s*(\d{1,5}))?")


def parse_pages(spec: str, count: int) -> list[int]:
    """'3, 1-2' gives [2, 0, 1]: zero-based, in the order written. A range may run backwards ('5-1')."""
    chosen: list[int] = []
    for part in spec.split(","):
        match = _RANGE.fullmatch(part.strip())
        if match is None:
            raise JobFailed("invalid_pages")
        first = int(match[1])
        last = int(match[2] or match[1])
        if not (1 <= first <= count and 1 <= last <= count):
            raise JobFailed("invalid_pages")
        step = 1 if last >= first else -1
        chosen.extend(range(first - 1, last - 1 + step, step))
        if len(chosen) > MAX_PAGES:
            raise JobFailed("too_many_pages")
    return chosen


def _read(path: str) -> bytes:
    try:
        with Path(path).open("rb") as handle:
            data = handle.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise JobFailed("input_unreadable") from error
    if len(data) > MAX_INPUT_BYTES:
        raise JobFailed("input_too_large")
    return data


def _reader(data: bytes) -> Any:
    from pypdf import PdfReader

    if not data.startswith(b"%PDF-"):
        raise JobFailed("not_a_pdf")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise JobFailed("encrypted")
        count = len(reader.pages)
    except (JobFailed, MemoryError):
        raise
    except Exception as error:
        raise JobFailed("damaged_pdf") from error
    if count < 1:
        raise JobFailed("damaged_pdf")
    if count > MAX_PAGES:
        raise JobFailed("too_many_pages")
    return reader


def _write(writer: Any, target: Path) -> None:
    with target.open("wb") as handle:
        writer.write(handle)


def _picture(data: bytes) -> Any:
    """One PNG or JPEG as an upright RGB image. Other formats never reach their decoders."""
    from PIL import Image, ImageOps

    try:
        image = Image.open(io.BytesIO(data), formats=("PNG", "JPEG"))
        if image.width * image.height > MAX_PIXELS:
            raise JobFailed("image_too_large")
        upright = ImageOps.exif_transpose(image)
        if upright.mode in ("RGBA", "LA", "P"):
            # PDF pages are paper: transparent parts become white, not black.
            layered = upright.convert("RGBA")
            paper = Image.new("RGB", layered.size, "white")
            paper.paste(layered, mask=layered.getchannel("A"))
            return paper
        return upright.convert("RGB")
    except (JobFailed, MemoryError):
        raise
    except Exception as error:
        raise JobFailed("unsupported_image") from error


def _info(data: bytes) -> dict[str, Any]:
    reader = _reader(data)
    details = reader.metadata or {}
    names = {"/Title": "title", "/Author": "author", "/Subject": "subject", "/Creator": "creator",
             "/Producer": "producer"}
    metadata = {label: str(details[key])[:500] for key, label in names.items() if details.get(key)}
    return {"pages": len(reader.pages), "metadata": metadata, "bytes": len(data)}


def _preview(data: bytes, page: int, target: Path, side: int = PREVIEW_SIDE) -> dict[str, Any]:
    import pypdfium2

    side = max(PREVIEW_MIN_SIDE, min(PREVIEW_MAX_SIDE, side))
    count = len(_reader(data).pages)
    if not 1 <= page <= count:
        raise JobFailed("invalid_pages")
    document = pypdfium2.PdfDocument(data)
    try:
        selected = document[page - 1]
        width, height = selected.get_size()
        if width <= 0 or height <= 0:
            raise JobFailed("damaged_pdf")
        # The longer side is fixed, so a page of any claimed size cannot ask for a huge bitmap.
        selected.render(scale=side / max(width, height)).to_pil().save(target, "PNG")
    finally:
        document.close()
    return {"pages": count, "page": page}


def _search(data: bytes, query: str) -> dict[str, Any]:
    """Pages that hold the words, and how many times each (case ignored). Scanned pages hold no text to find."""
    import pypdfium2

    needle = query.strip().casefold()
    if not needle or len(needle) > MAX_QUERY:
        raise JobFailed("invalid_query")
    count = len(_reader(data).pages)
    document = pypdfium2.PdfDocument(data)
    hits: list[dict[str, int]] = []
    total = 0
    try:
        for index in range(count):
            found = document[index].get_textpage().get_text_range().casefold().count(needle)
            if found:
                total += found
                if len(hits) < MAX_HITS:
                    hits.append({"page": index + 1, "count": found})
    finally:
        document.close()
    return {"pages": count, "matches": hits, "total": total}


def _text(data: bytes, target: Path, report: Callable[[int], None]) -> int:
    import pypdfium2

    count = len(_reader(data).pages)
    document = pypdfium2.PdfDocument(data)
    written = 0
    try:
        with target.open("w", encoding="utf-8-sig", newline="\r\n") as handle:
            for index in range(count):
                text = document[index].get_textpage().get_text_range().replace("\r\n", "\n")
                written += len(text.strip())
                if written > MAX_TEXT:
                    raise JobFailed("output_too_large")
                handle.write(f"--- Page {index + 1} ---\n{text}\n")
                report(10 + 80 * (index + 1) // count)
    finally:
        document.close()
    if not written:
        # A scanned page holds a picture, not text; reading it needs OCR.
        raise JobFailed("no_text")
    return count


def _split(data: bytes, every: int, target: Path, report: Callable[[int], None]) -> tuple[int, int]:
    from pypdf import PdfWriter

    reader = _reader(data)
    count = len(reader.pages)
    starts = range(0, count, every)
    size = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for number, start in enumerate(starts, start=1):
            writer = PdfWriter()
            writer.append(reader, pages=list(range(start, min(start + every, count))), import_outline=False)
            part = io.BytesIO()
            writer.write(part)
            size += part.tell()
            if size > MAX_OUTPUT_BYTES:
                raise JobFailed("output_too_large")
            archive.writestr(f"part-{number:04d}.pdf", part.getvalue())
            report(10 + 80 * number // len(starts))
    return count, len(starts)


def _images(data: bytes, target: Path, report: Callable[[int], None]) -> tuple[int, int]:
    reader = _reader(data)
    count = len(reader.pages)
    found = size = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, page in enumerate(reader.pages, start=1):
            try:
                for number, image in enumerate(page.images, start=1):
                    suffix = Path(image.name).suffix.lower()
                    if not re.fullmatch(r"\.[a-z0-9]{1,5}", suffix):
                        suffix = ".bin"
                    size += len(image.data)
                    found += 1
                    if found > MAX_ENTRIES or size > MAX_OUTPUT_BYTES:
                        raise JobFailed("output_too_large")
                    # Our own names only: a name from the document never becomes a file name.
                    archive.writestr(f"page-{index:04d}-image-{number:03d}{suffix}", image.data)
            except (JobFailed, MemoryError):
                raise
            except Exception as error:
                raise JobFailed("image_not_extractable") from error
            report(10 + 80 * index // count)
    if not found:
        raise JobFailed("no_images")
    return count, found


def _from_images(inputs: list[bytes], target: Path, report: Callable[[int], None]) -> int:
    pictures = []
    pixels = 0
    for index, data in enumerate(inputs, start=1):
        picture = _picture(data)
        pixels += picture.width * picture.height
        if pixels > 4 * MAX_PIXELS:
            raise JobFailed("image_too_large")
        pictures.append(picture)
        report(10 + 70 * index // len(inputs))
    pictures[0].save(target, "PDF", save_all=True, append_images=pictures[1:], resolution=150)
    return len(pictures)


def _compress(data: bytes, quality: int | None, target: Path, report: Callable[[int], None]) -> int:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.append(_reader(data))
    count = len(writer.pages)
    for index, page in enumerate(writer.pages, start=1):
        if quality is not None:
            for image in page.images:
                # Only photographs without transparency: other images would be damaged or grow.
                if image.image is not None and image.image.mode in ("RGB", "L"):
                    image.replace(image.image, quality=quality)
        page.compress_content_streams()
        report(10 + 75 * index // count)
    writer.compress_identical_objects()
    _write(writer, target)
    if target.stat().st_size >= len(data):
        raise JobFailed("not_smaller")
    return count


def _perform(
    operation: str, inputs: list[bytes], options: dict[str, Any], target: Path, report: Callable[[int], None],
) -> dict[str, int]:
    from pypdf import PdfWriter

    files = 1
    if operation == "from_images":
        pages = _from_images(inputs, target, report)
    elif operation == "merge":
        writer = PdfWriter()
        pages = 0
        for index, data in enumerate(inputs, start=1):
            reader = _reader(data)
            pages += len(reader.pages)
            if pages > MAX_PAGES:
                raise JobFailed("too_many_pages")
            writer.append(reader)
            report(10 + 75 * index // len(inputs))
        _write(writer, target)
    elif operation == "pages":
        reader = _reader(inputs[0])
        chosen = parse_pages(str(options.get("pages", "")), len(reader.pages))
        writer = PdfWriter()
        writer.append(reader, pages=chosen, import_outline=False)
        _write(writer, target)
        pages = len(chosen)
    elif operation == "rotate":
        reader = _reader(inputs[0])
        writer = PdfWriter()
        writer.append(reader)
        pages = len(writer.pages)
        spec = str(options.get("pages") or f"1-{pages}")
        for index in sorted(set(parse_pages(spec, pages))):
            writer.pages[index].rotate(int(options["angle"]))
        _write(writer, target)
    elif operation == "split":
        pages, files = _split(inputs[0], int(options.get("every", 1)), target, report)
    elif operation == "images":
        pages, files = _images(inputs[0], target, report)
    elif operation == "text":
        pages = _text(inputs[0], target, report)
    elif operation == "compress":
        pages = _compress(inputs[0], options.get("quality"), target, report)
    else:
        raise JobFailed("unknown_operation")
    return {"pages": pages, "files": files}


def run(params: dict[str, Any], workdir: Path, report: Callable[[int], None]) -> dict[str, Any]:
    """Worker target. `params`: operation, inputs (paths), staging (folder), options."""
    operation = str(params["operation"])
    paths = [str(item) for item in params["inputs"]]
    options = dict(params.get("options") or {})
    if not 1 <= len(paths) <= MAX_INPUTS:
        raise JobFailed("input_count")
    inputs = []
    total = 0
    for path in paths:
        data = _read(path)
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise JobFailed("input_too_large")
        inputs.append(data)
    report(5)
    staging = Path(str(params["staging"]))
    try:
        if operation == "info":
            return _info(inputs[0])
        if operation == "preview":
            side = int(options.get("side", PREVIEW_SIDE))
            return _preview(inputs[0], int(options.get("page", 1)), staging / "page.png", side)
        if operation == "search":
            return _search(inputs[0], str(options.get("query", "")))
        suffix = OUTPUT_SUFFIXES.get(operation)
        if suffix is None:
            raise JobFailed("unknown_operation")
        target = staging / f"result{suffix}"
        result = _perform(operation, inputs, options, target, report)
    except (JobFailed, MemoryError):
        raise
    except Exception as error:
        # pypdf and PDFium raise many types for broken files; the text may quote the document.
        raise JobFailed("damaged_pdf") from error
    size = target.stat().st_size
    if size > MAX_OUTPUT_BYTES:
        raise JobFailed("output_too_large")
    return {**result, "input_bytes": total, "output_bytes": size}
