"""How long PDF tools, recognition and translation take (TEST-PERF-PDF, -OCR, -TRN).

Timed as the screens do it: from the request until the finished result has been fetched, with the real local service,
the real protected worker and the real models. Every result is also checked, so that a fast wrong answer does not pass.
The first run prepares the worker and fills the file cache: it is printed, and not held to the limit.

Only the limit of one printed page (6 s to a Word file) comes from the product contract. The others are our own, wide
enough for a slow shared test computer; they catch a tool that hangs or gets much slower, and promise nothing.
The pages are clean and generated. This says nothing about real scans or about a person's own computer.
"""

import difflib
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import psutil
import pypdfium2
import pytest
from docx import Document
from PIL import Image, ImageDraw, ImageFont
from test_pdf import Client, client, make_pdf
from test_translate import MODELS, needs_models

from core import document_views
from core.logging_config import EXTRA_KEY
from engine import ocr, ocr_views, pdf_views, translate_views
from jobs.models import Job, JobState

__all__ = ["client"]

RUNS = 5
REPEATS = 40
PAGES = 50
PROGRAM = ocr.find_tesseract()
FONT = {"darwin": "/System/Library/Fonts/Supplemental/Arial.ttf",
        "linux": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"}.get(
            sys.platform, str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "Fonts/arial.ttf"))
SENTENCES = (
    "The office will remain closed on Monday.", "Please send the report before Friday.",
    "The meeting will start at ten in the morning.", "All files are kept on this computer.",
    "The new rules apply to every department.", "You can collect your card from the front desk.",
    "The school will open again next week.", "Water supply will stop for two hours today.",
    "Every form must be signed by the manager.", "The train to Delhi leaves in the evening.",
)
HINDI = (
    "यह कार्यालय सोमवार को बंद रहेगा।", "कृपया अपनी रिपोर्ट समय पर भेजें।", "बैठक सुबह दस बजे शुरू होगी।",
    "सभी कागज इस कमरे में रखे हैं।", "स्कूल अगले सप्ताह फिर खुलेगा।",
)
PARAGRAPHS = 3  # of all sentences: about one page


def timed(capsys: pytest.CaptureFixture[str], name: str, limit: float, once: Callable[[int], None]) -> None:
    """Runs it once to warm up and then RUNS times; the slowest of those decides."""
    took = []
    for number in range(RUNS + 1):
        begun = time.perf_counter()
        once(number)
        took.append(time.perf_counter() - begun)
    first, rest = took[0], sorted(took[1:])
    with capsys.disabled():  # the numbers are the point of the test, also when it passes
        print(f"\nMEASURED {name}: n={RUNS} p50={rest[RUNS // 2]:.2f} max={rest[-1]:.2f} s, "
              f"first {first:.2f} s, limit {limit:g} s", flush=True)
    assert rest[-1] <= limit, f"{name} took {rest[-1]:.2f} s, the limit is {limit:g} s"


def finished(client: Client, path: str, body: dict[str, object]) -> str:
    status, started = client.call("POST", path, body)
    assert status == 202, started
    job = client.finish(started["job_id"])
    assert job.state == "succeeded", job.error_code
    return str(job.pk)


def test_pdf_tools(client: Client, capsys: pytest.CaptureFixture[str]) -> None:
    """TEST-PERF-PDF: a page shown, two files of 50 pages joined, and the text of 50 pages."""
    service = pdf_views.current_pdf_service()
    assert service is not None
    service.enabled = True
    ids = [client.pick(make_pdf(client.folder / f"{name}.pdf", [width] * PAGES, f"Synthetic line {name}"))
           for name, width in (("one", 400), ("two", 300))]

    def show(number: int) -> None:
        status, look = client.call("POST", "/api/v1/pdf/look/", {"document": ids[0], "page": number + 1})
        assert status == 200 and look["png"].startswith("iVBOR")

    def output(operation: str, documents: list[str], target: Path) -> None:
        document_views.set_save_picker(lambda _suffix: str(target))
        finished(client, "/api/v1/pdf/run/", {"operation": operation, "documents": documents})

    def merge(number: int) -> None:
        output("merge", ids, client.folder / f"joined-{number}.pdf")

    def text(number: int) -> None:
        output("text", ids[:1], client.folder / f"text-{number}.txt")

    timed(capsys, "PDF page shown", 3, show)
    timed(capsys, f"PDF files joined, {2 * PAGES} pages", 10, merge)
    timed(capsys, f"PDF text of {PAGES} pages", 10, text)
    for number in range(RUNS + 1):
        joined = pypdfium2.PdfDocument(client.folder / f"joined-{number}.pdf")
        try:
            assert [round(joined[page].get_size()[0]) for page in (0, PAGES - 1, PAGES, 2 * PAGES - 1)] == [
                400, 400, 300, 300]
            assert len(joined) == 2 * PAGES
        finally:
            joined.close()
        found = (client.folder / f"text-{number}.txt").read_text(encoding="utf-8-sig")
        assert found.count("Synthetic line one") >= PAGES


def test_the_pdf_worker_ends_well_every_time(client: Client, caplog: pytest.LogCaptureFixture) -> None:
    """One text job of many ended with a crash on hosted Windows on 2027-01-02. The report says how each one ended."""
    service = pdf_views.current_pdf_service()
    assert service is not None
    service.enabled = True
    picked = client.pick(make_pdf(client.folder / "many.pdf", [400] * PAGES, "Synthetic line"))
    ended = []
    for number in range(REPEATS):
        target = client.folder / f"many-{number}.txt"
        document_views.set_save_picker(lambda _suffix, target=target: str(target))
        status, started = client.call("POST", "/api/v1/pdf/run/", {"operation": "text", "documents": [picked]})
        assert status == 202, started
        job = client.finish(started["job_id"])
        if job.state != "succeeded":
            ended.append((number, job.error_code))
    how = [getattr(record, EXTRA_KEY) for record in caplog.records if record.msg == "worker_crashed"]
    assert not ended, f"{len(ended)} of {REPEATS} failed: {ended}, {how}"


@pytest.mark.skipif(PROGRAM is None, reason="NOT RUN: a protected Tesseract is not installed")
def test_recognition_of_one_printed_page(client: Client, capsys: pytest.CaptureFixture[str]) -> None:
    """TEST-PERF-OCR: one clean A4 page at 150 dpi, from the picture to a saved Word file."""
    service = ocr_views._service
    assert service is not None
    if sys.platform == "win32":
        service.enabled = True
    assert service.enabled, "the parser container is not verified on this computer"
    lines = [SENTENCES[row % len(SENTENCES)] for row in range(25)]
    page = Image.new("L", (1240, 1754), 255)
    draw, font = ImageDraw.Draw(page), ImageFont.truetype(FONT, 32)
    for row, line in enumerate(lines):
        draw.text((110, 110 + row * 60), line, font=font, fill=0)
    source = client.folder / "page.png"
    page.save(source, dpi=(150, 150))
    document_views.set_image_picker(lambda: str(source))
    status, picked = client.call("POST", "/api/v1/ocr/pick/", {"kind": "image"})
    assert status == 200, picked
    choice = {"document": picked["document"]["id"], "language": "eng", "columns": False}

    def read(number: int) -> None:
        job = finished(client, "/api/v1/ocr/run/", choice)
        status, result = client.call("GET", f"/api/v1/ocr/result/{job}/")
        assert status == 200
        document_views.set_save_picker(lambda _suffix: str(client.folder / f"page-{number}.docx"))
        saved = client.call("POST", "/api/v1/ocr/save/", {"format": "docx", "text": result["text"]})
        assert saved[0] == 200 and saved[1]["saved"] is True, saved

    timed(capsys, "recognition of one page to DOCX", 6, read)
    for number in range(RUNS + 1):
        found = [item.text for item in Document(str(client.folder / f"page-{number}.docx")).paragraphs if item.text]
        assert difflib.SequenceMatcher(None, "\n".join(found), "\n".join(lines)).ratio() > 0.98


@needs_models
@pytest.mark.parametrize("direction", ["en-hi", "hi-en"])
def test_translation(client: Client, capsys: pytest.CaptureFixture[str], direction: str) -> None:
    """TEST-PERF-TRN: one sentence, and about one page."""
    service = translate_views._service
    assert service is not None
    service.models = MODELS
    sentences = SENTENCES if direction == "en-hi" else HINDI * 2

    def run(text: str) -> None:
        job = finished(client, "/api/v1/translate/run/", {"direction": direction, "text": text})
        status, result = client.call("GET", f"/api/v1/translate/result/{job}/")
        assert status == 200
        lines = result["text"].split("\n")
        assert len(lines) == len(text.split("\n"))
        for line in lines:
            hindi = sum("\u0900" <= letter <= "\u097f" for letter in line)
            latin = sum(letter.isascii() and letter.isalpha() for letter in line)
            assert (hindi > latin) if direction == "en-hi" else (latin > hindi), "it is not in the other language"

    timed(capsys, f"translation {direction}, one sentence", 10, lambda _: run(sentences[0]))
    page = "\n".join([" ".join(sentences)] * PARAGRAPHS)
    timed(capsys, f"translation {direction}, {len(page.split())} words", 30, lambda _: run(page))


@needs_models
def test_the_model_leaves_memory_after_the_translation(client: Client, capsys: pytest.CaptureFixture[str]) -> None:
    """TEST-PERF-UNLOAD: the model is loaded in a worker of its own, which ends with the job."""
    service = translate_views._service
    assert service is not None
    service.models = MODELS
    me = psutil.Process()
    body = {"direction": "en-hi", "text": "\n".join([" ".join(SENTENCES)] * PARAGRAPHS)}
    finished(client, "/api/v1/translate/run/", body)  # what this process itself loads once is not the model
    before, known = me.memory_full_info().uss, {child.pid for child in me.children(recursive=True)}
    status, started = client.call("POST", "/api/v1/translate/run/", body)
    assert status == 202, started
    most, workers, end = 0, set(), time.monotonic() + 90
    while Job.objects.get(pk=started["job_id"]).state in (JobState.QUEUED, JobState.RUNNING):
        assert time.monotonic() < end, "the job did not finish"
        for child in me.children(recursive=True):
            if child.pid not in known:
                workers.add(child.pid)
                try:
                    most = max(most, child.memory_info().rss)
                except psutil.Error:
                    continue
        time.sleep(0.01)
    assert client.finish(started["job_id"]).state == "succeeded"
    end = time.monotonic() + 10
    while workers & {child.pid for child in me.children(recursive=True)} and time.monotonic() < end:
        time.sleep(0.05)
    left = (me.memory_full_info().uss - before) / 1024 ** 2
    with capsys.disabled():
        print(f"\nMEASURED model in memory: {most / 1024 ** 2:.0f} MB in the worker, {left:.1f} MB kept afterwards")
    assert most > 50 * 1024 ** 2, "no worker with a model was seen, so its end proves nothing"
    assert not workers & {child.pid for child in me.children(recursive=True)}, "the worker with the model still runs"
    assert left < 20
