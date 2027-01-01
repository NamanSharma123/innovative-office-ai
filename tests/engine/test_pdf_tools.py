# ruff: noqa: S105, S106 - made-up passwords for generated files
"""PDF changes on generated files, run through the same worker function the protected worker calls."""

import io
import threading
import uuid
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pypdfium2
import pytest
from PIL import Image, ImageDraw
from pypdf import PasswordType, PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from engine import pdf, pdf_stamp
from engine.pdf_service import PdfService
from jobs.registry import JobContext, JobFailed

Run = Callable[..., tuple[dict[str, Any], Path]]


def made(path: Path, *texts: str, rotate: int = 0) -> Path:
    """One page for each text, in Helvetica at a known place. Page n is 400 + n points wide."""
    writer = PdfWriter()
    for number, text in enumerate(texts, start=1):
        page = writer.add_blank_page(400 + number, 600)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 24 Tf 50 500 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
        if rotate:
            page.rotate(rotate)
    writer.write(path)
    return path


@pytest.fixture
def run(tmp_path: Path) -> Run:
    def call(operation: str, *files: Path, **extra: Any) -> tuple[dict[str, Any], Path]:
        staging = tmp_path / uuid.uuid4().hex
        staging.mkdir()
        params = {"operation": operation, "inputs": [str(file) for file in files], "staging": str(staging)}
        special = {key: extra.pop(key) for key in ("password", "stamp") if key in extra}
        result = pdf.run({**params, **special, "options": extra}, staging, lambda _: None)
        return result, staging / f"result{pdf.output_suffix(operation, len(files))}"

    return call


def widths(path: Path) -> list[int]:
    return [int(page.mediabox.width) for page in PdfReader(path).pages]


def dark(path: Path, page: int = 0) -> int:
    picture = pypdfium2.PdfDocument(path)[page].render(scale=1).to_pil().convert("L")
    return sum(picture.histogram()[:250])


def test_extract_reorder_and_delete_pages(run: Run, tmp_path: Path) -> None:
    source = made(tmp_path / "a.pdf", "One", "Two", "Three", "Four")
    before = source.read_bytes()
    assert widths(run("pages", source, pages="2-3")[1]) == [402, 403]
    assert widths(run("pages", source, pages="4, 1, 3-2")[1]) == [404, 401, 403, 402]
    result, target = run("delete", source, pages="2, 4")
    assert (result["pages"], widths(target)) == (2, [401, 403])
    for wrong, code in (("1-4", "nothing_left"), ("5", "invalid_pages")):
        with pytest.raises(JobFailed) as failure:
            run("delete", source, pages=wrong)
        assert failure.value.code == code
    assert source.read_bytes() == before


def test_pictures_to_pdf_and_pages_to_pictures(run: Run, tmp_path: Path) -> None:
    files = []
    for name, colour in (("red.png", "red"), ("blue.jpg", "blue")):
        Image.new("RGB", (300, 150), colour).save(tmp_path / name)
        files.append(tmp_path / name)
    _, joined = run("from_images", *files)
    result, archive = run("to_images", joined)
    assert result["files"] == 2
    with zipfile.ZipFile(archive) as pages:
        assert pages.namelist() == ["page-0001.png", "page-0002.png"]
        colours = [Image.open(io.BytesIO(pages.read(name))).convert("RGB").getpixel((100, 100))
                   for name in pages.namelist()]
    assert colours[0][0] > 200 > 60 > colours[0][2]
    assert colours[1][2] > 200 > 60 > colours[1][0]


def test_text_extraction(run: Run, tmp_path: Path) -> None:
    text = run("text", made(tmp_path / "a.pdf", "Office order", "Second"))[1].read_text("utf-8-sig")
    places = [text.index(part) for part in ("--- Page 1 ---", "Office order", "--- Page 2 ---", "Second")]
    assert places == sorted(places)
    with pytest.raises(JobFailed, match="no_text"):
        run("text", made(tmp_path / "empty.pdf", ""))


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_watermark_and_numbers_are_upright_on_every_page(run: Run, tmp_path: Path, rotate: int) -> None:
    source = made(tmp_path / "a.pdf", "One", "Two", rotate=rotate)
    _, marked = run("watermark", source, text="DRAFT")
    assert "One" in PdfReader(marked).pages[0].extract_text()
    assert all(dark(marked, page) > dark(source, page) + 1_000 for page in (0, 1))
    _, numbered = run("number", source, start=7)
    document = pypdfium2.PdfDocument(numbered)
    for index, label in enumerate(("7", "8")):
        page = document[index]
        width, _ = page.get_size()
        # The strip along the visible bottom edge, whichever way the page was turned, holds just the number.
        words = page.get_textpage()
        assert words.get_text_bounded(left=width / 2 - 20, bottom=15, right=width / 2 + 20, top=40).strip() == label


def test_hindi_watermark_uses_the_applications_own_drawing(run: Run, tmp_path: Path) -> None:
    source = made(tmp_path / "a.pdf", "One")
    with pytest.raises(JobFailed, match="text_unsupported"):
        run("watermark", source, text="गोपनीय")
    stamp = tmp_path / "stamp.png"
    if not pdf_stamp.draw("गोपनीय", stamp):
        pytest.skip("drawn by the application on macOS only")
    assert dark(run("watermark", source, text="गोपनीय", stamp=str(stamp))[1]) > dark(source) + 1_000


def test_password_is_added_and_only_the_right_person_removes_it(run: Run, tmp_path: Path) -> None:
    source = made(tmp_path / "a.pdf", "Secret")
    _, locked = run("protect", source, password="सही password 9")
    assert PdfReader(locked).is_encrypted
    assert b"Secret" not in locked.read_bytes()
    assert PdfReader(locked).decrypt("wrong password") == PasswordType.NOT_DECRYPTED
    _, opened = run("unprotect", locked, password="सही password 9")
    assert not PdfReader(opened).is_encrypted
    assert "Secret" in PdfReader(opened).pages[0].extract_text()

    writer = PdfWriter()
    writer.append(str(source))
    writer.encrypt("open me", "the owner", permissions_flag=0, algorithm="AES-256")
    limited = tmp_path / "limited.pdf"
    writer.write(limited)
    assert run("unprotect", limited, password="the owner")[0]["pages"] == 1
    for file, password, code in ((locked, "wrong password", "wrong_password"), (source, "x", "not_protected"),
                                 (limited, "open me", "owner_password_needed")):
        with pytest.raises(JobFailed) as failure:
            run("unprotect", file, password=password)
        assert failure.value.code == code
    with pytest.raises(JobFailed, match="invalid_password"):
        run("protect", source, password="short")
    with pytest.raises(JobFailed, match="encrypted"):
        run("rotate", locked, angle=90)


def test_note_and_highlight(run: Run, tmp_path: Path) -> None:
    source = made(tmp_path / "a.pdf", "Budget and budget", "Nothing")
    _, noted = run("note", source, page=2, text="जाँच करें")
    _, noted = run("note", noted, page=2, text="Again")
    first, second = (item.get_object() for item in PdfReader(noted).pages[1]["/Annots"])
    assert (first["/Contents"], second["/Contents"]) == ("जाँच करें", "Again")
    assert first["/Rect"] != second["/Rect"]
    assert "/Annots" not in PdfReader(noted).pages[0]
    _, marked = run("highlight", source, text="budget")
    marks = [item.get_object() for item in PdfReader(marked).pages[0]["/Annots"]]
    assert [mark["/Subtype"] for mark in marks] == ["/Highlight"] * 2
    assert float(marks[0]["/Rect"][0]) == pytest.approx(50, abs=4)
    picture = pypdfium2.PdfDocument(marked)[0].render(scale=1).to_pil().convert("RGB")
    assert any(red > 200 and blue < 80 for red, _, blue in picture.get_flattened_data())
    for operation, options, code in (("highlight", {"text": "absent"}, "words_not_found"),
                                     ("note", {"page": 3, "text": "x"}, "invalid_pages"),
                                     ("note", {"page": 1, "text": " "}, "invalid_text")):
        with pytest.raises(JobFailed) as failure:
            run(operation, source, **options)
        assert failure.value.code == code


def test_batch_makes_one_zip_and_stops_on_a_bad_file(run: Run, tmp_path: Path) -> None:
    files = [made(tmp_path / "a.pdf", "One"), made(tmp_path / "b.pdf", "Two", "Three")]
    for operation, options in (("rotate", {"angle": 90}), ("watermark", {"text": "COPY"}), ("number", {}),
                               ("compress", {}), ("text", {}), ("protect", {"password": "long enough"})):
        result, archive = run(operation, *files, **options)
        with zipfile.ZipFile(archive) as made_files:
            assert len(made_files.namelist()) == 2, operation
        assert (result["files"], result["pages"]) == (2, 3)
    broken = tmp_path / "c.pdf"
    broken.write_bytes(b"%PDF-broken")
    with pytest.raises(JobFailed):
        run("rotate", files[0], broken, angle=90)


def test_print_copy_holds_pictures_only(tmp_path: Path) -> None:
    source = made(tmp_path / "a.pdf", "One", "Two", rotate=90)
    assert pdf.run({"operation": "print", "inputs": [str(source)], "staging": str(tmp_path), "options": {}},
                   tmp_path, lambda _: None) == {"pages": 2}
    page = PdfReader(tmp_path / "print.pdf").pages[1]
    assert (float(page.mediabox.width), float(page.mediabox.height)) == pytest.approx((600, 402), abs=1)
    assert page.extract_text() == ""
    assert len(page.images) == 1


def test_words_and_passwords_never_reach_the_job_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = PdfService(tmp_path)
    service.enabled = True
    source, target, queue = made(tmp_path / "a.pdf", "One"), tmp_path / "out.pdf", Mock()
    service.submit(queue, "protect", [source], target, {}, {"password": "very secret 1"})
    stored = queue.submit.call_args.args[1]
    assert "very secret 1" not in str(stored)
    given: dict[str, Any] = {}

    def worker(job_id: str, params: dict[str, Any], *_: Any) -> dict[str, Any]:
        given.update(params)
        return pdf.run(params, tmp_path, lambda _: None)

    monkeypatch.setattr(service, "_worker", worker)
    context = JobContext(uuid.uuid4().hex, stored, threading.Event(), lambda: False, lambda _: None)
    service.job_kind().handler(context)  # type: ignore[misc]
    assert given["password"] == "very secret 1"
    assert PdfReader(target).is_encrypted
    assert not service._private
    with pytest.raises(JobFailed, match="content_unavailable"):
        service.job_kind().handler(context)  # type: ignore[misc]


def test_a_photo_page_is_drawn_as_seen(run: Run, tmp_path: Path) -> None:
    picture = Image.new("RGB", (200, 400), "white")
    ImageDraw.Draw(picture).rectangle((0, 0, 200, 100), fill="black")
    picture.save(tmp_path / "p.png")
    _, joined = run("from_images", tmp_path / "p.png")
    page = pypdfium2.PdfDocument(joined)[0].render(scale=1).to_pil().convert("L")
    assert page.getpixel((page.width // 2, 5)) < 60
    assert page.getpixel((page.width // 2, page.height - 5)) > 200
