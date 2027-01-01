"""Hindi, mixed, turned and damaged pages, and searchable PDF, with the real Tesseract inside the parser container.

Needs a protected Tesseract and, for Hindi, the pinned language file in the folder named by IOAI_LANGUAGE_DATA. Clean
generated print only: this says nothing about photographs, real scans or handwriting. The packaged Mac application has
the same checks in tests/native/test_macos_parsers.py.
"""

import difflib
import os
import random
import sys
import threading
import uuid
from pathlib import Path
from typing import Any

import pypdfium2
import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont
from pypdf import PdfReader

from core.private_dirs import ensure_private_directory
from engine import ocr
from engine.ocr_service import OcrService
from jobs.registry import JobContext, JobFailed

LANGUAGE_DATA = Path(os.environ.get("IOAI_LANGUAGE_DATA", r"D:\InnovativeOfficeAI_Data\models\tessdata"))
PROGRAM = None if sys.platform == "darwin" else ocr.find_tesseract()
pytestmark = pytest.mark.skipif(PROGRAM is None, reason="NOT RUN: a protected Tesseract is not installed")
needs_hindi = pytest.mark.skipif(
    PROGRAM is None or "hin" not in ocr.available_choices(PROGRAM, LANGUAGE_DATA),
    reason="NOT RUN: the Hindi language data is not on this computer",
)
LINES = ("The office is open on Monday.", "Please send the report today.", "Invoice number 48213 is paid.",
         "All files are kept offline.", "Meeting starts at ten.")
HINDI = "यह भारत सरकार का पत्र है"
HINDI_LINES = ("यह भारत सरकार का पत्र है", "कार्यालय सोमवार को बंद रहेगा", "कृपया अपना आवेदन समय पर जमा करें",
               "बैठक सुबह दस बजे शुरू होगी", "सभी कागज इस कमरे में रखे हैं")
LATIN_FONTS = ("arial.ttf", "liberation/LiberationSans-Regular.ttf")
HINDI_FONTS = ("Nirmala.ttc", "Nirmala.ttf", "mangal.ttf", "lohit-devanagari/Lohit-Devanagari.ttf")


def font(names: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont:
    folder = Path("/usr/share/fonts/truetype") if sys.platform == "linux" else (
        Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "Fonts")
    for name in names:
        path = folder / name
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    raise AssertionError(f"none of these fonts is on this computer: {names}")


def scan(hindi: str = "") -> Image.Image:
    image = Image.new("L", (1240, 900), 255)
    draw = ImageDraw.Draw(image)
    for row, line in enumerate(LINES):
        draw.text((90, 90 + row * 80), line, font=font(LATIN_FONTS, 44), fill=0)
    if hindi:
        draw.text((90, 600), hindi, font=font(HINDI_FONTS, 64), fill=0)
    return image


@pytest.fixture
def service(tmp_path: Path) -> OcrService:
    made = OcrService(ensure_private_directory(tmp_path / "private"), LANGUAGE_DATA)
    assert made.enabled, "the parser container is not verified on this computer"
    return made


def read(service: OcrService, source: Image.Image | Path, language: str = "eng", **options: Any) -> dict[str, Any]:
    if isinstance(source, Image.Image):
        path = service.temp_root.parent / f"{uuid.uuid4().hex}.png"
        source.save(path)
        source = path
    params = {"image": str(source), "language": language, "columns": False, **options}
    context = JobContext(uuid.uuid4().hex, params, threading.Event(), lambda: False, lambda _: None)
    service.job_kind().handler(context)  # type: ignore[misc]
    found = service.result(context.job_id)
    assert found is not None
    assert not list(service.temp_root.iterdir()), "a working folder was left behind"
    return found


def damaged(kind: str) -> Image.Image:
    page = scan()
    name, _, angle = kind.partition(" ")
    if name in ("turned", "leaning"):
        return page.rotate(int(angle), expand=True, fillcolor=255)
    if name == "speckled":
        random.seed(1)
        dots = page.load()
        assert dots is not None
        for _ in range(40_000):
            dots[random.randrange(page.width), random.randrange(page.height)] = random.choice((0, 255))  # noqa: S311
        return page
    shadow = Image.linear_gradient("L").resize(page.size).point(lambda value: 40 + value * 0.6)
    return ImageChops.multiply(page.point(lambda value: 170 + value // 3), shadow)


@pytest.mark.parametrize(
    "kind", ["turned 90", "turned 180", "turned 270", "leaning 3", "leaning -6", "speckled", "pale"]
)
def test_turned_leaning_speckled_and_pale_pages_are_read(service: OcrService, kind: str) -> None:
    """TEST-OCR-40: every line is there, in order, and nearly every letter. Tesseract 5.3.4 on Ubuntu read one small
    "s" as a capital on two of these pages (2027-01-01); 5.4.0 on Windows read all of them exactly."""
    found = read(service, damaged(kind))
    lines = [line for line in found["text"].splitlines() if line]
    assert len(lines) == len(LINES), lines
    alike = [difflib.SequenceMatcher(None, *pair, autojunk=False).ratio() for pair in zip(lines, LINES, strict=True)]
    assert min(alike) >= 0.95 and sum(alike) / len(alike) >= 0.98, lines
    assert found["confidence"] > 85


def test_only_the_marked_region_is_read_and_a_blank_page_has_no_certainty(service: OcrService) -> None:
    """TEST-OCR-41"""
    found = read(service, scan(), region={"left": 0, "top": 0.18, "width": 1, "height": 0.09})
    assert found["text"] == LINES[1]
    blank = read(service, Image.new("L", (800, 800), 255))
    assert (blank["text"], blank["confidence"], blank["doubtful"]) == ("", None, [])
    with pytest.raises(JobFailed, match="invalid_region"):
        read(service, scan(), region={"left": 0.9, "top": 0, "width": 0.5, "height": 1})


@needs_hindi
def test_printed_hindi_is_read(service: OcrService) -> None:
    """TEST-OCR-42: a page of Hindi, held to the same measure as the English page of TEST-OCR-01.

    Single letters are misread at times: on 2027-01-01 a picture holding only two words gave one wrong vowel sign."""
    assert service.languages() == ["eng", "hin", "hin+eng"]
    image = Image.new("L", (1400, 700), 255)
    for row, line in enumerate(HINDI_LINES):
        ImageDraw.Draw(image).text((80, 60 + row * 110), line, font=font(HINDI_FONTS, 56), fill=0)
    found = " ".join(read(service, image, "hin")["text"].split())
    accuracy = difflib.SequenceMatcher(None, " ".join(HINDI_LINES), found, autojunk=False).ratio()
    print("Hindi similarity", round(accuracy, 3))
    assert accuracy >= 0.95, found


@needs_hindi
def test_a_mixed_scan_becomes_a_searchable_pdf(service: OcrService, tmp_path: Path) -> None:
    """TEST-OCR-43: read back with two other libraries; an English word lies where it is seen in the scan."""
    source, target = tmp_path / "scan.pdf", tmp_path / "searchable.pdf"
    scan(HINDI).save(source, "PDF", save_all=True, append_images=[scan()], resolution=150)
    assert PdfReader(source).pages[0].extract_text() == ""
    found = read(service, source, "hin+eng", searchable=True, target=str(target))
    assert found["pages"] == 2
    assert LINES[0] in found["text"] and "भारत सरकार" in found["text"]
    document = pypdfium2.PdfDocument(target)
    try:
        assert len(document) == 2 and [round(side) for side in document[0].get_size()] == [595, 432]
        words = document[0].get_textpage()
        assert words.search("सरकार").get_next() is not None
        assert document[1].get_textpage().search("Meeting").get_next() is not None
        hit = words.search("Invoice").get_next()
        words.count_rects()
        left, bottom, _, top = words.get_charbox(hit[0], loose=True)
        assert left == pytest.approx(90 * 72 / 150, abs=6)
        assert bottom < 432 - 270 * 72 / 150 and top > 432 - 300 * 72 / 150
    finally:
        document.close()
