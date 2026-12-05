"""OCR service, text outputs and API gate (TEST-OCR-05 on). Real Tesseract and real worker processes."""

import io
import threading
import zipfile
from pathlib import Path

import openpyxl
import pytest
from docx import Document
from PIL import Image, ImageDraw, ImageFont

from engine import ocr, ocr_service
from engine.ocr_service import OcrService
from engine.text_documents import write_docx, write_txt, write_xlsx
from jobs.process_runner import run_process_job
from jobs.registry import JobFailed, JobKind, JobStopped

PROGRAM = ocr.find_tesseract()
needs_tesseract = pytest.mark.skipif(PROGRAM is None, reason="NOT RUN: a protected Tesseract is not installed")
FONT = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 40)
ROWS = [("Item", "Quantity", "Price"), ("Paper", "12", "450"), ("Pencil", "30", "90")]


def table(path: Path) -> Path:
    image = Image.new("L", (1300, 330), 255)
    draw = ImageDraw.Draw(image)
    for row, cells in enumerate(ROWS):
        for column, cell in enumerate(cells):
            draw.text((60 + column * 420, 50 + row * 90), cell, font=FONT, fill=0)
    image.save(path)
    return path


def run(image: Path, tmp_path: Path, **extra: object) -> dict[str, object]:
    temp = tmp_path / "temp"
    temp.mkdir(exist_ok=True)
    params = {"image": str(image), "language": "eng", **extra}
    result = run_process_job(ocr.KIND, "1" * 32, params, temp, threading.Event(), 10**12, lambda _: None)
    assert not list(temp.glob("job-*"))
    return result


@needs_tesseract
def test_a_scanned_pdf_is_read_page_by_page(tmp_path: Path) -> None:
    """TEST-OCR-05"""
    pages = []
    for number in ("first", "second"):
        image = Image.new("L", (1200, 400), 255)
        ImageDraw.Draw(image).text((80, 150), f"This is the {number} page", font=FONT, fill=0)
        pages.append(image)
    source = tmp_path / "scan.pdf"
    pages[0].save(source, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    result = run(source, tmp_path)
    assert result["pages"] == 2
    text = str(result["text"])
    assert text.index("first page") < text.index("second page")


@needs_tesseract
def test_columns_keep_the_cells_of_a_clean_grid_apart(tmp_path: Path) -> None:
    """TEST-OCR-06: one clean synthetic grid. It does not show that real tables are reconstructed."""
    result = run(table(tmp_path / "table.png"), tmp_path, columns=True)
    assert [line.split("\t") for line in str(result["text"]).splitlines()] == [list(row) for row in ROWS]


def test_columns_come_from_the_space_between_words() -> None:
    """TEST-OCR-07"""
    header = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext"
    rows = ["5\t1\t1\t1\t1\t1\t0\t0\t50\t20\t90\ttwo", "5\t1\t1\t1\t1\t2\t58\t0\t50\t20\t90\twords",
            "5\t1\t1\t1\t1\t3\t400\t0\t50\t20\t90\tapart", "4\t1\t1\t1\t1\t0\t0\t0\t9\t9\t-1\t"]
    assert ocr.tab_columns("\n".join([header, *rows])) == "two words\tapart"


def test_language_data_from_the_application_folder_must_be_the_pinned_file(tmp_path: Path) -> None:
    """TEST-OCR-08"""
    program = tmp_path / "program"
    (program / "tessdata").mkdir(parents=True)
    (program / "tessdata" / "eng.traineddata").write_bytes(b"installed")
    models = tmp_path / "models"
    models.mkdir()
    (models / "hin.traineddata").write_bytes(b"changed or planted")
    assert ocr.language_data(program, models, "hin") is None
    assert ocr.available_choices(program, models) == ["eng"]
    # A language the application does not pin is never taken from the application folder.
    (models / "urd.traineddata").write_bytes(b"x")
    assert ocr.language_data(program, models, "urd") is None


def test_saved_text_is_text_only(tmp_path: Path) -> None:
    """TEST-OCR-09"""
    text = "=1+1\t<b>&\r\nनमस्ते\x00 दुनिया"
    write_xlsx(text, tmp_path / "a.xlsx")
    sheet = openpyxl.load_workbook(tmp_path / "a.xlsx").active
    assert sheet is not None
    assert [[cell.value for cell in row] for row in sheet.iter_rows()] == [["=1+1", "<b>&"], ["नमस्ते दुनिया", None]]
    assert sheet["A1"].data_type != "f"
    with zipfile.ZipFile(tmp_path / "a.xlsx") as archive:
        assert b"<f>" not in archive.read("xl/worksheets/sheet1.xml")
    write_docx(text, tmp_path / "a.docx")
    assert [p.text for p in Document(str(tmp_path / "a.docx")).paragraphs] == ["=1+1\t<b>&", "नमस्ते दुनिया"]
    write_txt(text, tmp_path / "a.txt")
    assert (tmp_path / "a.txt").read_text(encoding="utf-8-sig") == "=1+1\t<b>&\nनमस्ते दुनिया"


def test_the_product_refuses_user_pictures(tmp_path: Path) -> None:
    """TEST-OCR-10"""
    service = OcrService(tmp_path, tmp_path)
    assert ocr_service.OCR_USER_FILES_ENABLED is False and not service.enabled and not service.test_only
    with pytest.raises(JobFailed) as caught:
        service.look(tmp_path / "any.png", 1)
    assert caught.value.code == "ocr_disabled"


@needs_tesseract
def test_a_running_recognition_can_be_stopped(tmp_path: Path) -> None:
    """TEST-OCR-11"""
    source = table(tmp_path / "table.png")
    stop = threading.Event()
    stop.set()
    temp = tmp_path / "temp"
    temp.mkdir()
    kind = JobKind(name="ocr_image", timeout_seconds=60, target="engine.ocr:recognize", process_limit=4)
    with pytest.raises(JobStopped):
        run_process_job(kind, "2" * 32, {"image": str(source), "language": "eng"}, temp, stop, 10**12, lambda _: None)


@needs_tesseract
def test_damaged_inputs_have_fixed_codes(tmp_path: Path) -> None:
    """TEST-OCR-12"""
    (tmp_path / "bad.pdf").write_bytes(b"%PDF-1.7 nothing here")
    buffer = io.BytesIO()
    Image.new("L", (40, 40)).save(buffer, "PNG")
    (tmp_path / "cut.png").write_bytes(buffer.getvalue()[:30])
    for name, code in (("bad.pdf", "damaged_pdf"), ("cut.png", "ocr_failed")):
        with pytest.raises(JobFailed) as caught:
            run(tmp_path / name, tmp_path)
        assert caught.value.code == code
