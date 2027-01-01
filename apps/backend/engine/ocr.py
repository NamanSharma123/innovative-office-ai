"""Offline OCR of a picture or a scanned PDF with an installed Tesseract.

An image or PDF is untrusted input to a native parser. It runs in the limited job worker (memory,
process count, time), which limits damage but is NOT a sandbox, so user files stay closed off until the isolation
gate that also holds back
opening documents is met. Printed text only; layout, tables and handwriting are not reconstructed.
"""

import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from core.trusted_path import is_protected_program
from engine.pdf import parse_pages
from jobs.process_runner import run_process_job
from jobs.registry import JobFailed, JobKind

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PDF_BYTES = 100 * 1024 * 1024
MAX_SIDE = 10_000
MAX_PIXELS = 40_000_000
MAX_TEXT = 200_000
TIMEOUT_SECONDS = 120
LANGUAGES = ("eng", "hin")
# What the screen may ask for.
CHOICES = ("eng", "hin", "hin+eng")
# The order given to Tesseract. English first read mixed pages better in the experiment.
TESSERACT_LANGUAGES = {"eng": "eng", "hin": "hin", "hin+eng": "eng+hin"}
MAX_VARIANT_PIXELS = 12_000_000
MAX_PDF_PAGES = 50
SEARCHABLE_DPI = 200
PICTURE_DPI = 200       # what a photographed page is taken to be, for the size of its PDF page
SURE = 60               # Tesseract's own certainty, 0-100; words below it are listed for the user to check
MAX_DOUBTFUL = 30
TURN_BELOW = 70         # a page read with less certainty than this may be lying on its side
PDF_DPI = 300
# Language data the application keeps in its own folder is used only if it is exactly this published file
# (tesseract-ocr/tessdata_fast 4.1.0, Apache-2.0).
APP_LANGUAGE_DATA = {"hin": "4c73ffc59d497c186b19d1e90f5d721d678ea6b2e277b719bee4e2af12271825"}
_PNG = b"\x89PNG\r\n\x1a\n"


def application_folder() -> Path | None:
    """Where a packaged build keeps its own files; None when running from source."""
    return Path(getattr(sys, "_MEIPASS")) if getattr(sys, "frozen", False) else None  # noqa: B009


def find_tesseract() -> Path | None:
    """The copy shipped inside a packaged build, which is as trustworthy as the application's own files. Otherwise the
    machine-wide installation (never PATH), and only if ordinary users cannot change it."""
    bundled = application_folder()
    if sys.platform == "darwin":
        from engine.macos_ocr import LIBRARY

        if bundled is not None and (bundled / "tesseract" / LIBRARY).is_file():
            return bundled / "tesseract"
        return None
    if sys.platform == "linux":
        from engine.macos_ocr import find_on_linux

        return find_on_linux(bundled)
    if bundled is not None and (bundled / "tesseract" / "tesseract.exe").is_file():
        return bundled / "tesseract"
    if sys.platform != "win32":
        return None
    import winreg

    try:
        access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion", 0, access) as key:
            program = Path(str(winreg.QueryValueEx(key, "ProgramFilesDir")[0])) / "Tesseract-OCR"
    except OSError:
        return None
    if not (program / "tesseract.exe").is_file() or not is_protected_program(program, ("tesseract.exe",)):
        return None
    return program


def installed_languages(program: Path) -> tuple[str, ...]:
    return tuple(name for name in LANGUAGES if (program / "tessdata" / f"{name}.traineddata").is_file())


def image_size(data: bytes) -> tuple[str, int, int]:
    """(suffix, width, height) from a PNG or JPEG header. Anything else is refused before Tesseract sees it."""
    if data.startswith(_PNG) and data[12:16] == b"IHDR" and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        return ".png", width, height
    if data.startswith(b"\xff\xd8"):
        position = 2
        while position + 9 <= len(data) and data[position] == 0xFF:
            marker = data[position + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                height, width = struct.unpack(">HH", data[position + 5 : position + 9])
                return ".jpg", width, height
            length = struct.unpack(">H", data[position + 2 : position + 4])[0]
            if length < 2:
                break
            position += 2 + length
    raise JobFailed("unsupported_image")


def language_data(program: Path, language_dir: Path | None, name: str) -> bytes | None:
    """The language file from the protected installation, or a verified one from the application's folder."""
    installed = program / "tessdata" / f"{name}.traineddata"
    if name in LANGUAGES and installed.is_file():
        return installed.read_bytes()
    if language_dir is None or name not in APP_LANGUAGE_DATA:
        return None
    try:
        data = (language_dir / f"{name}.traineddata").read_bytes()
    except OSError:
        return None
    return data if hashlib.sha256(data).hexdigest() == APP_LANGUAGE_DATA[name] else None


def available_choices(program: Path | None, language_dir: Path | None) -> list[str]:
    if program is None:
        return []
    present = {name for name in LANGUAGES if language_data(program, language_dir, name) is not None}
    return [choice for choice in CHOICES if set(choice.split("+")) <= present]


def _words(tsv: str) -> dict[tuple[str, ...], list[tuple[int, int, int, float, str]]]:
    """Tesseract's word boxes by line: (left, width, height, confidence, text)."""
    lines: dict[tuple[str, ...], list[tuple[int, int, int, float, str]]] = {}
    for row in tsv.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) == 12 and cells[0] == "5" and cells[11].strip():
            box = (int(cells[6]), int(cells[8]), int(cells[9]), float(cells[10]), cells[11].strip())
            lines.setdefault(tuple(cells[1:5]), []).append(box)
    return lines


def confidence_score(tsv: str) -> float:
    """Higher for more text read with more certainty. Used only to compare readings of the same page."""
    return sum((word[3] - 50) * len(word[4]) for words in _words(tsv).values() for word in words)


def certainty(tsv: str) -> tuple[float, int, list[str]]:
    """(sum of certainty by letter, letters, words read with little certainty)."""
    words = [word for line in _words(tsv).values() for word in line]
    total = sum(max(0.0, min(100.0, word[3])) * len(word[4]) for word in words)
    return total, sum(len(word[4]) for word in words), [word[4][:60] for word in words if word[3] < SURE]


def average(tsv: str) -> float:
    total, letters, _ = certainty(tsv)
    return total / letters if letters else 0.0


def crop(picture: Any, region: dict[str, Any] | None) -> Any:
    """The part of the page the user marked, given as fractions of its width and height."""
    if not region:
        return picture
    left, top = float(region["left"]), float(region["top"])
    right, bottom = left + float(region["width"]), top + float(region["height"])
    if not (0 <= left < right <= 1.0001 and 0 <= top < bottom <= 1.0001):
        raise JobFailed("invalid_region")
    box = (int(left * picture.width), int(top * picture.height), round(right * picture.width),
           round(bottom * picture.height))
    if box[2] - box[0] < 10 or box[3] - box[1] < 10:
        raise JobFailed("invalid_region")
    return picture.crop(box)


def skew(page: Any) -> float:
    """Degrees to turn a page so its lines of text lie level: the angle at which rows of dark and light differ most."""
    from PIL import Image, ImageOps

    small = page.copy()
    small.thumbnail((700, 700))
    small = ImageOps.invert(ImageOps.autocontrast(small))
    rows = small.height

    def sharpness(angle: float) -> float:
        turned = small.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=0)
        profile = turned.resize((1, rows), Image.Resampling.BOX).convert("F").tobytes()
        values = struct.unpack(f"{rows}f", profile)
        return float(sum((after - before) ** 2 for before, after in zip(values, values[1:], strict=False)))

    best = max((step / 2 for step in range(-20, 21)), key=sharpness)
    return max((best + step / 10 for step in range(-4, 5)), key=sharpness)


def tab_columns(tsv: str) -> str:
    """Word boxes as rows of tab-separated cells.

    Words closer than a wide space form a cell. Columns are the horizontal bands that cells of the multi-cell rows
    occupy, so an empty cell stays empty and right-aligned figures stay in their column. It is still a guess from
    positions: no ruling lines are read, and merged or wrapped cells come out wrong.
    """
    rows: list[list[tuple[int, int, str]]] = []
    for words in _words(tsv).values():
        words.sort()
        gap = 1.5 * sorted(word[2] for word in words)[len(words) // 2]
        cells = [(words[0][0], words[0][0] + words[0][1], words[0][4])]
        for left, width, _, _, word in words[1:]:
            start, end, text = cells[-1]
            if left - end > gap:
                cells.append((left, left + width, word))
            else:
                cells[-1] = (start, left + width, f"{text} {word}")
        rows.append(cells)
    bands: list[list[int]] = []
    for start, end in sorted((cell[0], cell[1]) for cells in rows if len(cells) > 1 for cell in cells):
        if bands and start <= bands[-1][1]:
            bands[-1][1] = max(bands[-1][1], end)
        else:
            bands.append([start, end])
    output = []
    for cells in rows:
        if len(cells) == 1 or not bands:
            output.append("\t".join(cell[2] for cell in cells))
            continue
        placed = [""] * len(bands)
        for start, _, text in cells:
            index = max((i for i, band in enumerate(bands) if band[0] <= start), default=0)
            placed[index] = f"{placed[index]} {text}".strip()
        output.append("\t".join(placed).rstrip("\t"))
    return "\n".join(output)


def variants(picture: Path, workdir: Path, region: dict[str, Any] | None = None) -> list[Path]:
    """The page as it is, with uneven light removed, and with speckle removed.

    Each helps some damaged pages and harms others, so all are read and the most confident reading is kept (measured on
    generated pages: scripts/experiments/ocr_preprocessing.py). Very large pages are read as they are only.
    """
    from PIL import Image, ImageChops, ImageFilter, ImageOps

    try:
        with Image.open(picture, formats=("PNG", "JPEG")) as opened:
            page = crop(ImageOps.exif_transpose(opened).convert("L"), region)
        original = workdir / "page-original.png"
        page.save(original)
        if page.width * page.height > MAX_VARIANT_PIXELS:
            return [original]
        paper = page.filter(ImageFilter.GaussianBlur(25))
        flat = workdir / "page-flat.png"
        ImageOps.invert(ImageChops.subtract(paper, page)).save(flat)
        median = workdir / "page-median.png"
        page.filter(ImageFilter.MedianFilter(3)).save(median)
    except (JobFailed, MemoryError):
        raise
    except Exception as error:
        raise JobFailed("ocr_failed") from error
    return [original, flat, median]


def _checked_picture(data: bytes) -> str:
    suffix, width, height = image_size(data)
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE and width * height <= MAX_PIXELS):
        raise JobFailed("image_too_large")
    return suffix


def _pages(data: bytes, workdir: Path, wanted: str = "") -> Iterator[tuple[int, int, Path, float]]:
    """(position, how many, picture file, pixels for each PDF point) for each page read: the picture itself, or each
    PDF page rendered by PDFium. `wanted` ('2, 4-6') limits a PDF to those pages, in the order written."""
    if not data.startswith(b"%PDF-"):
        suffix = _checked_picture(data)
        copy = workdir / f"input{suffix}"
        copy.write_bytes(data)
        yield 1, 1, copy, 1.0
        return
    import pypdfium2

    try:
        document = pypdfium2.PdfDocument(data)
    except pypdfium2.PdfiumError as error:
        raise JobFailed("encrypted" if "password" in str(error).lower() else "damaged_pdf") from error
    try:
        count = len(document)
        if not 1 <= count <= MAX_PDF_PAGES:
            raise JobFailed("too_many_pages" if count else "damaged_pdf")
        indexes = parse_pages(wanted, count) if wanted.strip() else list(range(count))
        for position, index in enumerate(indexes, start=1):
            page = document[index]
            width, height = page.get_size()
            if width <= 0 or height <= 0:
                raise JobFailed("damaged_pdf")
            # A page of any claimed size cannot ask for a huge bitmap.
            scale = min(PDF_DPI / 72, (MAX_PIXELS / 4 / (width * height)) ** 0.5, MAX_SIDE / max(width, height))
            target = workdir / "page.png"
            page.render(scale=scale, grayscale=True).to_pil().save(target, "PNG")
            yield position, len(indexes), target, scale
    finally:
        document.close()


def _read_page(
    candidate: Path, program: Path, models: Path, choice: str, columns: bool, workdir: Path,
) -> tuple[str, str]:
    """(text, word boxes) of one picture."""
    if sys.platform != "win32":
        from engine.macos_ocr import read

        plain_text, boxes = read(program, models, TESSERACT_LANGUAGES[choice], candidate, columns)
        return (tab_columns(boxes) if columns else plain_text), boxes
    command = [
        str(program / "tesseract.exe"), str(candidate), str(workdir / "out"), "--tessdata-dir", str(models),
        "-l", TESSERACT_LANGUAGES[choice], "-c", "tessedit_create_txt=1", "-c", "tessedit_create_tsv=1",
    ]
    # Page mode 6 reads straight across, which keeps the cells of a row together.
    command += ["--psm", "6"] if columns else []
    try:
        done = subprocess.run(  # noqa: S603 - protected program, fixed arguments, our own file names
            command, capture_output=True, timeout=TIMEOUT_SECONDS, check=False, input=b"",
            cwd=workdir, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise JobFailed("timeout") from error
    plain, table = workdir / "out.txt", workdir / "out.tsv"
    if done.returncode != 0 or not plain.is_file() or not table.is_file():
        raise JobFailed("ocr_failed")
    boxes = table.read_text(encoding="utf-8", errors="replace")
    text = tab_columns(boxes) if columns else plain.read_text(encoding="utf-8", errors="replace")
    plain.unlink()
    table.unlink()
    return text, boxes


def _upright(candidates: list[Path], read_page: Callable[[Path], tuple[str, str]], workdir: Path) -> tuple[str, str]:
    """Reads the first candidate. If it reads badly, the page is tried on its other sides, then levelled, and every
    candidate is rewritten to match the way that read best."""
    from PIL import Image

    def turn(angle: float) -> None:
        for path in candidates:
            with Image.open(path, formats=("PNG",)) as opened:
                turned = opened.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
            turned.save(path)

    first = candidates[0]
    best, quarter = read_page(first), 0
    if average(best[1]) < TURN_BELOW:
        trial = workdir / "page-turned.png"
        for angle in (90, 180, 270):
            with Image.open(first, formats=("PNG",)) as opened:
                opened.rotate(angle, expand=True).save(trial)
            reading = read_page(trial)
            if confidence_score(reading[1]) > confidence_score(best[1]):
                best, quarter = reading, angle
        if quarter:
            turn(quarter)
    with Image.open(first, formats=("PNG",)) as opened:
        lean = skew(opened.convert("L"))
    if abs(lean) >= 0.4:
        trial = workdir / "page-level.png"
        with Image.open(first, formats=("PNG",)) as opened:
            level = opened.rotate(lean, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
        level.save(trial)
        reading = read_page(trial)
        if confidence_score(reading[1]) > confidence_score(best[1]):
            best = reading
            turn(lean)
    return best


def searchable_page(picture: Path, tsv: str, dpi: float) -> Any:
    """A PDF page showing the scan, with the words that were read lying invisibly over it.

    The invisible letters use a font without shapes, made here, whose only content is which character each code means;
    so Hindi can be found and copied without shipping or embedding a font.
    """
    from PIL import Image
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject

    with Image.open(picture, formats=("PNG",)) as opened:
        shown = opened.convert("L")
    factor = 72 / dpi
    base = io.BytesIO()
    if dpi > SEARCHABLE_DPI:
        smaller = SEARCHABLE_DPI / dpi
        pixels = (max(1, round(shown.width * smaller)), max(1, round(shown.height * smaller)))
        shown.resize(pixels, Image.Resampling.LANCZOS).save(base, "PDF", resolution=SEARCHABLE_DPI, quality=80)
    else:
        shown.save(base, "PDF", resolution=dpi, quality=80)
    height = shown.height * factor
    writer = PdfWriter(clone_from=PdfReader(base))
    page = writer.pages[0]

    codes: dict[str, tuple[int, int]] = {}
    content = ["q BT 3 Tr"]
    for row in tsv.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) != 12 or cells[0] != "5" or not cells[11].strip():
            continue
        left, top, wide, tall = (int(cell) * factor for cell in cells[6:10])
        word = "".join(letter for letter in cells[11].strip() if letter.isprintable() or letter in "\u200c\u200d") + " "
        size = max(1.0, tall)
        # Every letter of the font is half its size wide, so the word is stretched to the width it has in the scan.
        stretch = 100 * max(wide, 0.5) / (max(1, len(word) - 1) * 0.5 * size)
        content.append(f"{stretch:.2f} Tz 1 0 0 1 {left:.2f} {height - top - tall:.2f} Tm")
        for letter in word:
            font, code = codes.setdefault(letter, (len(codes) // 256, len(codes) % 256))
            content.append(f"/T{font} {size:.2f} Tf <{code:02X}> Tj")
    content.append("ET Q")
    if codes:
        fonts = DictionaryObject()
        for index in range((len(codes) - 1) // 256 + 1):
            mine = {code: letter for letter, (font, code) in codes.items() if font == index}
            lines = [f"<{code:02X}> <{letter.encode('utf-16-be').hex().upper()}>" for code, letter in mine.items()]
            groups = [lines[at : at + 100] for at in range(0, len(lines), 100)]
            table = "".join(f"{len(group)} beginbfchar\n" + "\n".join(group) + "\nendbfchar\n" for group in groups)
            meaning = DecodedStreamObject()
            meaning.set_data((
                "/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Read def /CMapType 2 def\n"
                "1 begincodespacerange <00> <FF> endcodespacerange\n" + table
                + "endcmap CMapName currentdict /CMap defineresource pop end end"
            ).encode())
            empty = DecodedStreamObject()
            empty.set_data(b"500 0 0 0 500 1000 d1")
            last = max(mine)
            fonts[NameObject(f"/T{index}")] = writer._add_object(DictionaryObject({
                NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type3"),
                NameObject("/FontBBox"): ArrayObject([NumberObject(part) for part in (0, 0, 500, 1000)]),
                NameObject("/FontMatrix"): ArrayObject([FloatObject(part) for part in ("0.001", 0, 0, "0.001", 0, 0)]),
                NameObject("/CharProcs"): DictionaryObject({NameObject("/g"): writer._add_object(empty)}),
                NameObject("/Encoding"): DictionaryObject({
                    NameObject("/Type"): NameObject("/Encoding"),
                    NameObject("/Differences"): ArrayObject([NumberObject(0), *[NameObject("/g")] * (last + 1)]),
                }),
                NameObject("/FirstChar"): NumberObject(0), NameObject("/LastChar"): NumberObject(last),
                NameObject("/Widths"): ArrayObject([NumberObject(500)] * (last + 1)),
                NameObject("/ToUnicode"): writer._add_object(meaning),
            }))
        resources: Any = page["/Resources"]
        resources[NameObject("/Font")] = fonts
        layer = DecodedStreamObject()
        layer.set_data(b"\n" + "\n".join(content).encode("ascii"))
        existing = page["/Contents"].get_object()
        parts = list(existing) if isinstance(existing, ArrayObject) else [page.raw_get("/Contents")]
        page[NameObject("/Contents")] = ArrayObject([*parts, writer._add_object(layer.flate_encode())])
    made = io.BytesIO()
    writer.write(made)
    return PdfReader(made).pages[0]


def recognize(params: dict[str, Any], workdir: Path, report: Callable[[int], None]) -> dict[str, Any]:
    """Worker target. `params`: image (path to a PNG, JPEG or PDF), language; optionally language_dir, columns and
    staging. With `staging` the text is written there (it can be longer than one protocol line).

    `program`, if given, is the Tesseract folder the parent already checked: a restricted worker cannot read what the
    check needs. It comes only from the parent process, never from the user."""
    choice = str(params["language"])
    program = Path(str(params["program"])) if params.get("program") else find_tesseract()
    if program is None:
        raise JobFailed("ocr_unavailable")
    language_dir = Path(str(params["language_dir"])) if params.get("language_dir") else None
    if choice not in CHOICES:
        raise JobFailed("language_unavailable")
    # Tesseract reads one folder, so the checked language files are copied into this job's folder.
    models = workdir / "tessdata"
    models.mkdir()
    for name in choice.split("+"):
        model = language_data(program, language_dir, name)
        if model is None:
            raise JobFailed("language_unavailable")
        (models / f"{name}.traineddata").write_bytes(model)
    with Path(str(params["image"])).open("rb") as handle:
        data = handle.read(MAX_PDF_BYTES + 1)
    if len(data) > (MAX_PDF_BYTES if data.startswith(b"%PDF-") else MAX_IMAGE_BYTES):
        raise JobFailed("image_too_large")
    columns = bool(params.get("columns"))
    region = params.get("region") or None
    searchable = bool(params.get("searchable"))
    is_pdf = data.startswith(b"%PDF-")
    certain, letters = 0.0, 0
    doubtful: list[str] = []
    sheets: list[Any] = []

    def look(candidate: Path) -> tuple[str, str]:
        return _read_page(candidate, program, models, choice, columns, workdir)

    texts: list[str] = []
    length = count = 0
    report(5)
    for number, count, picture, scale in _pages(data, workdir, str(params.get("pages") or "")):
        candidates = variants(picture, workdir, region)
        text, boxes = _upright(candidates, look, workdir)
        best = (confidence_score(boxes), text, boxes)
        for candidate in candidates[1:]:
            text, boxes = look(candidate)
            # The page as it is comes first and keeps the lead on a tie.
            if confidence_score(boxes) > best[0]:
                best = (confidence_score(boxes), text, boxes)
        if searchable:
            sheets.append(searchable_page(candidates[0], best[2], scale * 72 if is_pdf else PICTURE_DPI))
        page_certain, page_letters, page_doubtful = certainty(best[2])
        certain, letters = certain + page_certain, letters + page_letters
        doubtful += page_doubtful[: MAX_DOUBTFUL - len(doubtful)]
        text = best[1].replace("\x0c", "").strip()
        texts.append(text)
        length += len(text)
        report(5 + 90 * number // count)
        if length >= MAX_TEXT and not searchable:
            break
    joined = "\n\n".join(texts).strip()
    result: dict[str, Any] = {"text": joined[:MAX_TEXT], "truncated": len(joined) > MAX_TEXT, "language": choice,
                              "pages": count, "confidence": round(certain / letters) if letters else None,
                              "doubtful": doubtful}
    if params.get("staging"):
        if searchable:
            from pypdf import PdfWriter

            writer = PdfWriter()
            for sheet in sheets:
                writer.add_page(sheet)
            with (Path(str(params["staging"])) / "searchable.pdf").open("wb") as output:
                writer.write(output)
        (Path(str(params["staging"])) / "result.json").write_text(json.dumps(result), encoding="utf-8")
        return {"pages": count}
    return result


def picture_preview(params: dict[str, Any], workdir: Path, report: Callable[[int], None]) -> dict[str, Any]:
    """Worker target: a small PNG of a picture or of one PDF page, written to `staging`."""
    import pypdfium2
    from PIL import Image, ImageOps

    with Path(str(params["image"])).open("rb") as handle:
        data = handle.read(MAX_PDF_BYTES + 1)
    page = int(params.get("page", 1))
    target = Path(str(params["staging"])) / "page.png"
    count = 1
    try:
        if data.startswith(b"%PDF-"):
            document = pypdfium2.PdfDocument(data)
            try:
                count = len(document)
                if not 1 <= page <= count:
                    raise JobFailed("invalid_pages")
                width, height = document[page - 1].get_size()
                document[page - 1].render(scale=900 / max(width, height, 1)).to_pil().save(target, "PNG")
            finally:
                document.close()
        else:
            _checked_picture(data)
            image = Image.open(io.BytesIO(data), formats=("PNG", "JPEG"))
            upright = ImageOps.exif_transpose(image).convert("RGB")
            upright.thumbnail((900, 900))
            upright.save(target, "PNG")
    except (JobFailed, MemoryError):
        raise
    except Exception as error:
        raise JobFailed("damaged_pdf" if data.startswith(b"%PDF-") else "unsupported_image") from error
    return {"pages": count, "page": page}


KIND = JobKind(
    name="ocr_image", timeout_seconds=TIMEOUT_SECONDS + 30, target="engine.ocr:recognize", process_limit=4,
    memory_limit_bytes=1024 * 1024 * 1024,
)


def recognize_file(
    image: Path, language: str, temp_root: Path, stop: threading.Event | None = None,
    language_dir: Path | None = None,
) -> dict[str, Any]:
    """Runs `recognize` in a limited worker. For application-controlled files only (see the module note)."""
    job_id = uuid.uuid4().hex
    params = {"image": str(image), "language": language, "language_dir": str(language_dir or "")}
    try:
        return run_process_job(
            KIND, job_id, params, temp_root, stop or threading.Event(),
            time.monotonic() + KIND.timeout_seconds, lambda _: None,
        )
    finally:
        shutil.rmtree(temp_root / f"job-{job_id}", ignore_errors=True)
