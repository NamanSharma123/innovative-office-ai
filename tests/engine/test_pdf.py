"""PDF tools: real worker processes and the real API, on synthetic files generated here.

Outputs are checked with a different library from the one that wrote them where possible (PDFium reads what pypdf
wrote). The product itself refuses user files; only these instances turn them on.
"""

import hashlib
import http.client
import io
import json
import sys
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pypdf
import pypdfium2
import pytest
from PIL import Image

from core import document_views, runtime
from engine import pdf_views
from engine.pdf import parse_pages
from engine.pdf_service import PDF_KIND, PdfService
from ioai_launcher.server import LocalServer
from jobs.models import Job, JobState
from jobs.process_runner import run_process_job
from jobs.registry import JobFailed, JobKind, JobStopped

ROOT = Path(__file__).resolve().parents[2]


class UnverifiedBoundary:
    """A computer on which the protected area does not pass its own check."""

    def verified(self, *, no_children: bool) -> bool:
        return False


_PLAIN: list[bool] = []


@pytest.fixture(params=["container", pytest.param("plain-worker", marks=pytest.mark.skipif(
    sys.platform != "win32", reason="NOT RUN: only Windows has the plain limited worker"))])
def where(request: pytest.FixtureRequest) -> Iterator[None]:
    """The operation tests run twice: inside the parser container, as the product does, and in the plain limited
    worker, where line coverage of the parser code can be recorded (nothing can be recorded from inside)."""
    _PLAIN[:] = [True] if request.param == "plain-worker" else []
    yield
    _PLAIN.clear()


def make_pdf(path: Path, widths: list[int], text: str = "") -> Path:
    """One page per width, so that the order of pages can be recognised afterwards."""
    writer = pypdf.PdfWriter()
    for width in widths:
        page = writer.add_blank_page(width=width, height=200)
        if text:
            from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
            })
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET\n".encode() * 40)
            page[NameObject("/Contents")] = writer._add_object(stream)
    writer.add_metadata({"/Title": "Synthetic रिपोर्ट"})
    with path.open("wb") as handle:
        writer.write(handle)
    return path


def widths_of(data: bytes | Path) -> list[int]:
    document = pypdfium2.PdfDocument(data)
    try:
        return [round(document[index].get_size()[0]) for index in range(len(document))]
    finally:
        document.close()


def work(operation: str, inputs: list[Path], tmp_path: Path, **options: Any) -> tuple[dict[str, Any], Path]:
    """Runs one operation in a real limited worker."""
    staging = tmp_path / f"staging-{time.monotonic_ns()}"
    staging.mkdir()
    temp = tmp_path / "temp"
    temp.mkdir(exist_ok=True)
    service = PdfService(temp)
    if _PLAIN:
        service.boundary = UnverifiedBoundary()  # type: ignore[assignment]
        service.enabled = True
    params = {"operation": operation, "inputs": [str(p) for p in inputs], "staging": str(staging), "options": options}
    result = service._worker("0" * 32, params, threading.Event(), 60, lambda _: None)
    assert not list(temp.iterdir()), "the worker folder was left behind"
    return result, staging


def failure(operation: str, inputs: list[Path], tmp_path: Path, **options: Any) -> str:
    with pytest.raises(JobFailed) as caught:
        work(operation, inputs, tmp_path, **options)
    return caught.value.code


def test_page_lists() -> None:
    assert parse_pages("3, 1-2", 3) == [2, 0, 1]
    assert parse_pages("3-1", 3) == [2, 1, 0]
    for bad in ("", "0", "4", "1-", "a", "1;2"):
        with pytest.raises(JobFailed):
            parse_pages(bad, 3)


@pytest.mark.usefixtures("where")
def test_merge_pages_rotate_split_and_properties(tmp_path: Path) -> None:
    first = make_pdf(tmp_path / "पहला.pdf", [100, 110])
    second = make_pdf(tmp_path / "second.pdf", [120])
    originals = [hashlib.sha256(p.read_bytes()).digest() for p in (first, second)]

    result, staging = work("merge", [first, second], tmp_path)
    assert widths_of(staging / "result.pdf") == [100, 110, 120] and result["pages"] == 3
    merged = staging / "result.pdf"

    _, staging = work("pages", [merged], tmp_path, pages="3,1")
    assert widths_of(staging / "result.pdf") == [120, 100]

    _, staging = work("rotate", [merged], tmp_path, pages="2", angle=90)
    pages = pypdf.PdfReader(staging / "result.pdf").pages
    assert [page.rotation for page in pages] == [0, 90, 0]

    result, staging = work("split", [merged], tmp_path, every=2)
    with zipfile.ZipFile(staging / "result.zip") as archive:
        assert archive.namelist() == ["part-0001.pdf", "part-0002.pdf"] and result["files"] == 2
        assert widths_of(archive.read("part-0002.pdf")) == [120]

    info, _ = work("info", [first], tmp_path)
    assert info["pages"] == 2 and info["metadata"]["title"] == "Synthetic रिपोर्ट"
    _, staging = work("preview", [first], tmp_path, page=2)
    with Image.open(staging / "page.png") as preview:
        assert max(preview.size) in range(899, 902)
    assert [hashlib.sha256(p.read_bytes()).digest() for p in (first, second)] == originals


@pytest.mark.usefixtures("where")
def test_text_pictures_and_compression(tmp_path: Path) -> None:
    source = make_pdf(tmp_path / "text.pdf", [300], text="Synthetic invoice 2026")
    _, staging = work("text", [source], tmp_path)
    assert "Synthetic invoice 2026" in (staging / "result.txt").read_text(encoding="utf-8-sig")

    result, staging = work("compress", [source], tmp_path)
    assert result["output_bytes"] < result["input_bytes"] == source.stat().st_size
    assert "Synthetic invoice 2026" in pypdf.PdfReader(staging / "result.pdf").pages[0].extract_text()

    picture, clear = tmp_path / "a.jpg", tmp_path / "b.png"
    Image.new("RGB", (300, 200), "red").save(picture)
    Image.new("RGBA", (200, 300), (0, 0, 0, 0)).save(clear)
    result, staging = work("from_images", [picture, clear], tmp_path)
    made = staging / "result.pdf"
    assert result["pages"] == 2 and len(widths_of(made)) == 2
    document = pypdfium2.PdfDocument(made)
    try:
        # A transparent picture becomes white paper, not black.
        assert document[1].render().to_pil().convert("RGB").getpixel((5, 5)) == (255, 255, 255)
    finally:
        document.close()

    result, staging = work("images", [made], tmp_path)
    with zipfile.ZipFile(staging / "result.zip") as archive:
        assert result["files"] == 2 and len(archive.namelist()) == 2
        assert all(name.startswith("page-000") for name in archive.namelist())
        with Image.open(io.BytesIO(archive.read(archive.namelist()[0]))) as extracted:
            assert extracted.size == (300, 200)


@pytest.mark.usefixtures("where")
def test_unusable_input_is_refused_with_a_fixed_code(tmp_path: Path) -> None:
    good = make_pdf(tmp_path / "good.pdf", [100])
    other = tmp_path / "other.pdf"
    other.write_bytes(b"this is not a PDF")
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7\n" + b"\x00garbage" * 50)
    locked = tmp_path / "locked.pdf"
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("secret", algorithm="RC4-128")
    with locked.open("wb") as handle:
        writer.write(handle)
    gif = tmp_path / "picture.png"
    Image.new("RGB", (5, 5)).save(gif, "GIF")

    assert failure("merge", [good, other], tmp_path) == "not_a_pdf"
    assert failure("info", [broken], tmp_path) == "damaged_pdf"
    assert failure("info", [locked], tmp_path) == "encrypted"
    assert failure("pages", [good], tmp_path, pages="2") == "invalid_pages"
    assert failure("text", [good], tmp_path) == "no_text"
    assert failure("images", [good], tmp_path) == "no_images"
    # Compressing a file that is already compressed gains nothing, and nothing is offered then.
    _, once = work("compress", [make_pdf(tmp_path / "t.pdf", [300], text="x")], tmp_path)
    assert failure("compress", [once / "result.pdf"], tmp_path) == "not_smaller"
    assert failure("from_images", [gif], tmp_path) == "unsupported_image"
    assert failure("merge", [tmp_path / "missing.pdf", good], tmp_path) == "input_unreadable"
    assert failure("merge", [good] * 21, tmp_path) == "input_count"


@pytest.mark.usefixtures("where")
def test_resource_limits(tmp_path: Path) -> None:
    """Declared sizes beyond the limits are refused; a stopped job ends its worker; memory is capped."""
    huge = tmp_path / "huge.png"
    Image.new("1", (8_000, 6_000)).save(huge)
    assert failure("from_images", [huge], tmp_path) == "image_too_large"
    large = tmp_path / "large.pdf"
    with large.open("wb") as handle:
        handle.truncate(100 * 1024 * 1024 + 1)
    assert failure("info", [large], tmp_path) == "input_too_large"

    source = make_pdf(tmp_path / "s.pdf", [100])
    stop = threading.Event()
    stop.set()
    staging = tmp_path / "stopped"
    staging.mkdir()
    params = {"operation": "info", "inputs": [str(source)], "staging": str(staging), "options": {}}
    with pytest.raises(JobStopped):
        PdfService(tmp_path)._worker("1" * 32, params, stop, 60, lambda _: None)
    starved = JobKind(name="x", timeout_seconds=60, target="engine.pdf:run", memory_limit_bytes=24 * 1024 * 1024)
    with pytest.raises(JobFailed):
        run_process_job(starved, "2" * 32, params, tmp_path, threading.Event(), time.monotonic() + 60, lambda _: None)


class Client:
    def __init__(self, server: LocalServer, session: runtime.Session, folder: Path, data: Path) -> None:
        self.server, self.session, self.folder, self.data = server, session, folder, data

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", self.session.port, timeout=60)
        headers = {
            "Authorization": f"Bearer {self.session.token}", "Origin": self.session.origin,
            "Content-Type": "application/json",
        }
        connection.request(method, path, None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        reply = json.loads(response.read())
        connection.close()
        return response.status, reply

    def pick(self, path: Path, kind: str = "pdf") -> str:
        setter = document_views.set_file_picker if kind == "pdf" else document_views.set_image_picker
        setter(lambda: str(path))
        status, reply = self.call("POST", "/api/v1/pdf/pick/", {"kind": kind})
        assert status == 200, reply
        assert str(self.folder) not in json.dumps(reply)
        return str(reply["document"]["id"])

    def finish(self, job_id: str) -> Job:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            job = Job.objects.get(pk=job_id)
            if job.state not in (JobState.QUEUED, JobState.RUNNING):
                return job
            time.sleep(0.05)
        raise AssertionError("the job did not finish")


@pytest.fixture
def client(tmp_path: Path) -> Iterator[Client]:
    folder = tmp_path / "मेरे दस्तावेज़"
    folder.mkdir()
    server = LocalServer(tmp_path / "data")
    session = server.start()
    try:
        yield Client(server, session, folder, tmp_path / "data")
    finally:
        document_views.set_file_picker(None)
        document_views.set_save_picker(None)
        document_views.set_image_picker(None)
        assert server.stop()


def test_the_product_refuses_user_files_before_any_dialog(client: Client) -> None:
    """Fail closed: no verified protected area, no dialog, no parser."""
    asked: list[str] = []
    document_views.set_file_picker(lambda: asked.append("open") or None)  # type: ignore[func-returns-value]
    document_views.set_save_picker(lambda _: asked.append("save") or None)  # type: ignore[func-returns-value]
    service = pdf_views.current_pdf_service()
    assert service is not None
    service.boundary = UnverifiedBoundary()  # type: ignore[assignment]
    assert client.call("GET", "/api/v1/pdf/") == (200, {"enabled": False, "test_only": False})
    for path, body in (
        ("/api/v1/pdf/pick/", {"kind": "pdf"}),
        ("/api/v1/pdf/look/", {"document": "x"}),
        ("/api/v1/pdf/run/", {"operation": "text", "documents": ["x"]}),
    ):
        status, reply = client.call("POST", path, body)
        assert (status, reply["reason"]) == (403, "pdf_disabled"), path
    assert asked == []
    with pytest.raises(JobFailed):
        service.look(client.folder / "any.pdf")


def test_nothing_in_the_product_forces_parser_input_on() -> None:
    """Only tests and development fixtures may bypass the protected-area check."""
    sources = [*(ROOT / "apps" / "backend").rglob("*.py"), *(ROOT / "apps" / "desktop").rglob("*.py")]
    text = "\n".join(path.read_text(encoding="utf-8") for path in sources)
    assert ".enabled = True" not in text
    assert "._forced = True" not in text


def test_the_whole_flow_over_http(client: Client) -> None:
    service = pdf_views.current_pdf_service()
    assert service is not None
    service.enabled = True
    first = make_pdf(client.folder / "one.pdf", [100])
    second = make_pdf(client.folder / "two.pdf", [130])
    ids = [client.pick(first), client.pick(second)]

    status, look = client.call("POST", "/api/v1/pdf/look/", {"document": ids[0]})
    assert status == 200 and look["pages"] == 1
    status, look = client.call("POST", "/api/v1/pdf/look/", {"document": ids[0], "page": 1})
    assert status == 200 and look["png"].startswith("iVBOR")

    target = client.folder / "joined.pdf"
    document_views.set_save_picker(lambda suffix: str(target))
    status, reply = client.call("POST", "/api/v1/pdf/run/", {"operation": "merge", "documents": ids})
    assert status == 202
    job = client.finish(reply["job_id"])
    assert job.state == JobState.SUCCEEDED and job.kind == PDF_KIND, job.error_code
    assert widths_of(target) == [100, 130]
    status, shown = client.call("GET", f"/api/v1/jobs/{job.pk}/")
    assert shown["measures"]["pages"] == 2 and shown["measures"]["output_bytes"] == target.stat().st_size
    assert str(client.folder) not in json.dumps(shown)

    # An existing file is never replaced.
    before = target.read_bytes()
    status, reply = client.call("POST", "/api/v1/pdf/run/", {"operation": "merge", "documents": ids})
    assert (status, reply["reason"]) == (409, "target_exists") and target.read_bytes() == before

    # A failing task leaves nothing at the destination and nothing in the temporary folder.
    other = client.folder / "out.txt"
    document_views.set_save_picker(lambda suffix: str(other))
    status, reply = client.call("POST", "/api/v1/pdf/run/", {"operation": "text", "documents": ids[:1]})
    assert client.finish(reply["job_id"]).error_code == "no_text" and not other.exists()
    assert not list((client.data / "tmp").glob("pdf-*"))

    for body in (
        {"operation": "merge", "documents": ids[:1]},
        {"operation": "pages", "documents": ids[:1]},
        {"operation": "rotate", "documents": ids[:1]},
        {"operation": "text", "documents": ids},
        {"operation": "text", "documents": ids[:1], "target": "C:/x.txt"},
    ):
        assert client.call("POST", "/api/v1/pdf/run/", body)[0] == 400, body
    assert client.call("POST", "/api/v1/pdf/run/", {"operation": "text", "documents": ["nope"]})[0] == 404
    status, reply = client.call("POST", "/api/v1/pdf/run/", {"operation": "from_images", "documents": ids[:1]})
    assert (status, reply["reason"]) == (400, "unsupported_type")

    # A document replaced after it was chosen is not used.
    first.unlink()
    make_pdf(first, [999])
    status, reply = client.call("POST", "/api/v1/pdf/look/", {"document": ids[0]})
    assert status == 400 and reply["reason"] == "file_changed"


@pytest.mark.usefixtures("where")
def test_thumbnails_zoom_and_text_search(tmp_path: Path) -> None:
    """TEST-PDF-30: a page at several sizes, and the pages that hold some words, read back independently."""
    source = make_pdf(tmp_path / "find.pdf", [300, 310], text="Synthetic invoice 2026 invoice")
    for side in (120, 400, 1800):
        _, staging = work("preview", [source], tmp_path, page=1, side=side)
        with Image.open(staging / "page.png") as picture:
            assert max(picture.size) in range(side - 1, side + 2)
    _, staging = work("preview", [source], tmp_path, page=1, side=50_000)   # a huge ask is cut to the limit
    with Image.open(staging / "page.png") as picture:
        assert max(picture.size) <= 2001
    found, _ = work("search", [source], tmp_path, query="INVOICE")
    assert found["total"] == 4 and found["matches"] == [{"page": 1, "count": 2}, {"page": 2, "count": 2}]
    none, _ = work("search", [source], tmp_path, query="absent words")
    assert none["total"] == 0 and none["matches"] == []
    assert failure("search", [source], tmp_path, query="   ") == "invalid_query"
    assert failure("search", [source], tmp_path, query="x" * 101) == "invalid_query"


def test_a_worker_answer_with_odd_search_hits_is_refused() -> None:
    """TEST-PDF-31: the search answer comes from a parser that read a hostile file: only page and count pass."""
    from jobs.parser_boundary import checked_result

    assert checked_result({"pages": 3, "total": 2, "matches": [{"page": 1, "count": 2}]})["total"] == 2
    for bad in (
        [{"page": 1, "count": 2, "text": "x"}], [{"page": "1", "count": 2}], [{"page": 0, "count": 2}],
        [{"page": 1, "count": True}], "x", [{"page": 1, "count": 1}] * 501, [None],
    ):
        with pytest.raises(JobFailed):
            checked_result({"pages": 1, "matches": bad})


def test_zoom_search_and_viewing_a_result_over_http(client: Client) -> None:
    """TEST-PDF-32"""
    service = pdf_views.current_pdf_service()
    assert service is not None
    service.enabled = True
    first = make_pdf(client.folder / "view.pdf", [100, 130], text="Synthetic invoice 2026")
    identifier = client.pick(first)
    status, look = client.call("POST", "/api/v1/pdf/look/", {"document": identifier, "page": 2, "side": 160})
    assert status == 200 and look["png"].startswith("iVBOR")
    status, found = client.call("POST", "/api/v1/pdf/look/", {"document": identifier, "query": "invoice"})
    assert status == 200 and found["total"] == 2 and [hit["page"] for hit in found["matches"]] == [1, 2]
    for body in (
        {"document": identifier, "side": 119, "page": 1}, {"document": identifier, "side": 2001, "page": 1},
        {"document": identifier, "query": "x", "page": 1}, {"document": identifier, "query": ""},
        {"document": identifier, "query": "x" * 101},
    ):
        assert client.call("POST", "/api/v1/pdf/look/", body)[0] == 400, body

    target = client.folder / "copy.pdf"
    document_views.set_save_picker(lambda suffix: str(target))
    body = {"operation": "pages", "documents": [identifier], "pages": "2"}
    status, reply = client.call("POST", "/api/v1/pdf/run/", body)
    job = client.finish(reply["job_id"])
    assert job.state == JobState.SUCCEEDED
    status, shown = client.call("POST", "/api/v1/pdf/result/", {"job_id": job.pk})
    assert status == 200 and shown["document"]["name"] == "copy.pdf"
    status, look = client.call("POST", "/api/v1/pdf/look/", {"document": shown["document"]["id"]})
    assert status == 200 and look["pages"] == 1
    assert client.call("POST", "/api/v1/pdf/result/", {"job_id": "nope"})[0] == 404
    assert client.call("POST", "/api/v1/pdf/result/", {"job_id": job.pk, "path": "C:/x.pdf"})[0] == 400


def test_the_developer_test_mode_takes_only_its_own_fixtures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The audit tool's service: not part of the product, and no product code refers to it."""
    monkeypatch.syspath_prepend(str(ROOT / "scripts" / "qa"))
    import pdf_fixtures

    known = make_pdf(tmp_path / "known.pdf", [100])
    other = make_pdf(tmp_path / "other.pdf", [101])
    temp = tmp_path / "temp"
    temp.mkdir()
    service = pdf_fixtures.FixturePdfService(temp, frozenset({pdf_fixtures.digest(known.read_bytes())}))
    assert service.test_only and not PdfService(temp).test_only
    assert service.look(known)["pages"] == 1
    with pytest.raises(JobFailed) as caught:
        service.look(other)
    assert caught.value.code == "not_a_test_fixture"
    known.write_bytes(other.read_bytes())
    with pytest.raises(JobFailed):
        service.look(known)
    for source in (ROOT / "apps").rglob("*.py"):
        assert "pdf_fixtures" not in source.read_text(encoding="utf-8"), source
