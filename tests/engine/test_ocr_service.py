"""OCR service, text outputs and API gate (TEST-OCR-05 on). Real Tesseract and real worker processes."""

import io
import sys
import threading
import zipfile
from pathlib import Path

import openpyxl
import pytest
from docx import Document
from PIL import Image, ImageChops, ImageDraw, ImageFont
from test_pdf import Client, client

from core import document_views
from engine import ocr, ocr_views
from engine.ocr_service import OcrService
from engine.text_documents import write_docx, write_txt, write_xlsx
from jobs.process_runner import run_process_job
from jobs.registry import JobFailed, JobKind, JobStopped

PROGRAM = ocr.find_tesseract()
needs_tesseract = pytest.mark.skipif(PROGRAM is None, reason="NOT RUN: a protected Tesseract is not installed")
FONT = ImageFont.truetype({
    "darwin": "/System/Library/Fonts/Supplemental/Arial.ttf",
    "linux": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
}.get(sys.platform, r"C:\Windows\Fonts\arial.ttf"), 40)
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
    if sys.platform != "win32":
        from mac_ocr_fixture import recognize_file

        return recognize_file(image, "eng", temp, **extra)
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
def test_only_the_chosen_pages_of_a_scan_are_read_in_the_order_written(tmp_path: Path) -> None:
    """TEST-OCR-31: page selection, checked on the recognised text of a three-page scan."""
    pages = []
    for number in ("alpha", "bravo", "charlie"):
        image = Image.new("L", (1200, 400), 255)
        ImageDraw.Draw(image).text((80, 150), f"This is the {number} page", font=FONT, fill=0)
        pages.append(image)
    source = tmp_path / "three.pdf"
    pages[0].save(source, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    chosen = run(source, tmp_path, pages="3, 1")
    text = str(chosen["text"])
    assert chosen["pages"] == 2 and "bravo" not in text and text.index("charlie") < text.index("alpha")
    one = run(source, tmp_path, pages="2")
    assert one["pages"] == 1 and "bravo" in str(one["text"]) and "alpha" not in str(one["text"])
    for bad in ("4", "0", "1-", "x", "1;2"):
        with pytest.raises(JobFailed) as caught:
            run(source, tmp_path, pages=bad)
        assert caught.value.code == "invalid_pages"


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


def test_an_empty_or_right_aligned_cell_stays_in_its_column() -> None:
    """TEST-OCR-15"""
    header = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext"

    def row(line: int, left: int, width: int, text: str) -> str:
        return f"5\t1\t1\t1\t{line}\t{left}\t{left}\t0\t{width}\t20\t90\t{text}"

    boxes = [row(1, 0, 60, "Item"), row(1, 300, 60, "Qty"), row(1, 600, 80, "Price"),
             row(2, 0, 70, "Paper"), row(2, 645, 35, "450"),
             row(3, 0, 70, "Pencil"), row(3, 330, 30, "30"), row(3, 660, 20, "90")]
    assert ocr.tab_columns("\n".join([header, *boxes])).split("\n") == [
        "Item\tQty\tPrice", "Paper\t\t450", "Pencil\t30\t90"]
    assert ocr.confidence_score("\n".join([header, row(1, 0, 60, "ab")])) == 80


@needs_tesseract
def test_an_unevenly_lit_page_is_still_read(tmp_path: Path) -> None:
    """TEST-OCR-16: generated shading, not a photograph."""
    image = Image.new("L", (1300, 330), 255)
    ImageDraw.Draw(image).text((60, 130), "The report is attached for approval", font=FONT, fill=0)
    ImageDraw.Draw(image).text((820, 220), "Number 4821", font=FONT, fill=0)
    ramp = Image.linear_gradient("L").rotate(90).resize(image.size).point(lambda value: 70 + value * 185 // 255)
    ImageChops.multiply(image, ramp).save(tmp_path / "shaded.png")
    text = str(run(tmp_path / "shaded.png", tmp_path)["text"])
    assert "report is attached for approval" in text and "4821" in text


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


class UnverifiedBoundary:
    def verified(self, *, no_children: bool) -> bool:
        return False


def test_the_product_refuses_user_pictures(tmp_path: Path) -> None:
    """TEST-OCR-10"""
    service = OcrService(tmp_path, tmp_path)
    service.boundary = UnverifiedBoundary()  # type: ignore[assignment]
    assert not service.enabled and not service.test_only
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
    if sys.platform != "win32":
        from mac_ocr_fixture import recognize_file

        with pytest.raises(JobStopped):
            recognize_file(source, "eng", temp, stop)
        return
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


__all__ = ["client"]


def test_the_api_refuses_before_any_dialog(client: Client) -> None:
    """TEST-OCR-13"""
    asked: list[str] = []
    service = ocr_views._service
    assert service is not None
    service.boundary = UnverifiedBoundary()  # type: ignore[assignment]
    document_views.set_image_picker(lambda: asked.append("dialog"))
    status, state = client.call("GET", "/api/v1/ocr/")
    assert status == 200 and state["enabled"] is False and state["test_only"] is False
    for path, body in (
        ("pick", {"kind": "image"}), ("look", {"document": "x"}), ("run", {"document": "x", "language": "eng"}),
        ("save", {"format": "txt", "text": "a"}),
    ):
        status, reply = client.call("POST", f"/api/v1/ocr/{path}/", body)
        assert (status, reply.get("reason")) == (403, "ocr_disabled"), (path, reply)
    assert not asked


@needs_tesseract
@pytest.mark.parametrize("where", ["container", "plain-worker"])
def test_the_whole_flow_over_http(client: Client, where: str) -> None:
    """TEST-OCR-14: an instance turned on by the test, on a picture the test made."""
    service = ocr_views._service
    assert service is not None
    if where == "plain-worker" and sys.platform != "win32":
        # An uncontained test worker is unsupported on macOS and Linux. Verify refusal explicitly.
        service.boundary = UnverifiedBoundary()  # type: ignore[assignment]
        assert not service.enabled
        assert client.call("GET", "/api/v1/ocr/")[1]["enabled"] is False
        return
    if where == "plain-worker":
        # Line coverage cannot be recorded inside the container, so the same flow also runs without it.
        service.boundary = UnverifiedBoundary()  # type: ignore[assignment]
    if sys.platform == "win32":
        service.enabled = True
    source = table(client.folder / "table.png")
    document_views.set_image_picker(lambda: str(source))
    status, picked = client.call("POST", "/api/v1/ocr/pick/", {"kind": "image"})
    assert status == 200 and str(client.folder) not in str(picked)
    document = picked["document"]["id"]
    status, look = client.call("POST", "/api/v1/ocr/look/", {"document": document})
    assert status == 200 and look["png"].startswith("iVBOR")
    choice = {"document": document, "language": "eng", "columns": True}
    status, started = client.call("POST", "/api/v1/ocr/run/", choice)
    assert status == 202, started
    job = client.finish(started["job_id"])
    assert job.state == "succeeded", job.error_code
    # The text is not in the job record.
    assert "Pencil" not in str(job.result)
    status, result = client.call("GET", f"/api/v1/ocr/result/{started['job_id']}/")
    assert status == 200 and "Pencil	30" in result["text"]
    assert client.call("GET", f"/api/v1/ocr/result/{'0' * 32}/")[0] == 404
    target = client.folder / "out.xlsx"
    document_views.set_save_picker(lambda suffix: str(target))
    save = {"format": "xlsx", "text": result["text"]}
    assert client.call("POST", "/api/v1/ocr/save/", save) == (200, {"saved": True, "name": "out.xlsx"})
    before = target.read_bytes()
    assert client.call("POST", "/api/v1/ocr/save/", save)[0] == 409
    assert target.read_bytes() == before
    document_views.set_save_picker(lambda suffix: None)
    assert client.call("POST", "/api/v1/ocr/save/", save) == (200, {"saved": False, "name": None})
    assert client.call("POST", "/api/v1/ocr/save/", {**save, "path": "x"})[0] == 400
