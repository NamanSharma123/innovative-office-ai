"""OCR foundation with the REAL Tesseract on synthetic images (TEST-OCR). Accuracy is measured, not assumed."""

import difflib
import io
import json
import os
import struct
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from engine import ocr
from jobs.registry import JobFailed

if sys.platform != "win32":
    from mac_ocr_fixture import recognize_file
else:
    from engine.ocr import recognize_file

PROGRAM = ocr.find_tesseract()
needs_tesseract = pytest.mark.skipif(PROGRAM is None, reason="NOT RUN: a protected Tesseract is not installed")
FONT = {
    "darwin": Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    "linux": Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
}.get(sys.platform, Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "Fonts" / "arial.ttf")
LINES = ["Government of India, Department of Records", "Reference number 4821 dated 3 December 2026",
         "The quarterly report is attached for approval."]


def picture(path: Path, kind: str = "PNG") -> Path:
    image = Image.new("L", (1400, 320), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(FONT), 40)
    for row, line in enumerate(LINES):
        draw.text((40, 40 + row * 80), line, font=font, fill=0)
    image.save(path, kind)
    return path


@needs_tesseract
@pytest.mark.parametrize(("name", "kind"), [("page.png", "PNG"), ("page.jpg", "JPEG")])
def test_clean_printed_english_is_read_in_the_limited_worker(tmp_path: Path, name: str, kind: str) -> None:
    """TEST-OCR-01"""
    result = recognize_file(picture(tmp_path / name, kind), "eng", tmp_path)
    expected = " ".join(LINES)
    accuracy = difflib.SequenceMatcher(None, expected, " ".join(result["text"].split()), autojunk=False).ratio()
    report = Path(os.environ.get("IOAI_NATIVE_REPORT_DIR") or tmp_path)
    report.mkdir(parents=True, exist_ok=True)
    (report / f"ocr-{kind.lower()}.json").write_text(json.dumps({"characters": len(expected), "similarity": accuracy}))
    # One synthetic page in one clear font: this says nothing about photographs or scans.
    assert accuracy >= 0.95, result["text"]
    assert not any(path.name.startswith("job-") for path in tmp_path.iterdir())


@needs_tesseract
def test_a_language_that_is_not_installed_is_refused(tmp_path: Path) -> None:
    """TEST-OCR-02"""
    assert PROGRAM is not None
    if "hin" in ocr.installed_languages(PROGRAM):
        pytest.skip("NOT RUN: the Hindi language data is installed here")
    with pytest.raises(JobFailed) as caught:
        recognize_file(picture(tmp_path / "page.png"), "hin", tmp_path)
    assert caught.value.code == "language_unavailable"


@pytest.mark.parametrize("data", [b"", b"GIF89a....", b"%PDF-1.7", b"\xff\xd8\xff\xe0\x00\x00", ocr._PNG])
def test_anything_but_a_png_or_jpeg_header_is_refused(data: bytes) -> None:
    """TEST-OCR-03"""
    with pytest.raises(JobFailed):
        ocr.image_size(data)


@needs_tesseract
def test_an_image_declaring_huge_dimensions_is_refused_before_decoding(tmp_path: Path) -> None:
    """TEST-OCR-04"""
    buffer = io.BytesIO()
    Image.new("L", (4, 4)).save(buffer, "PNG")
    data = bytearray(buffer.getvalue())
    data[16:24] = struct.pack(">II", 60_000, 60_000)
    (tmp_path / "bomb.png").write_bytes(bytes(data))
    with pytest.raises(JobFailed) as caught:
        recognize_file(tmp_path / "bomb.png", "eng", tmp_path)
    assert caught.value.code == "image_too_large"
