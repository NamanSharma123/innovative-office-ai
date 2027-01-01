"""What the PDF and OCR endpoints accept and refuse. The readers themselves are replaced; they have their own tests."""

import http.client
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from core import document_views, runtime
from core.document_access import GRANTS
from engine import ocr_views, pdf_views
from engine.ocr_service import _checked_text
from ioai_launcher.server import LocalServer
from jobs.registry import JobFailed


class Api:
    def __init__(self, session: runtime.Session, folder: Path) -> None:
        self.session, self.folder = session, folder
        self.pdf, self.ocr = pdf_views.current_pdf_service(), ocr_views.current_ocr_service()
        self.asked: list[str] = []

    def post(self, path: str, body: Any, token: str | None = None) -> tuple[int, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", self.session.port, timeout=30)
        connection.request("POST", path, body=json.dumps(body), headers={
            "Authorization": f"Bearer {token or self.session.token}", "Origin": self.session.origin,
            "Content-Type": "application/json"})
        response = connection.getresponse()
        text = response.read().decode()
        connection.close()
        assert str(self.folder) not in text
        return response.status, json.loads(text)

    def document(self, name: str) -> str:
        path = self.folder / name
        if not path.exists():
            path.write_bytes(b"%PDF-1.7 generated" if name.endswith(".pdf") else b"\x89PNG\r\n\x1a\n")
        return GRANTS.grant(str(path), (path.suffix,)).document_id

    def save(self, suffix: str) -> str:
        self.asked.append(suffix)
        return str(self.folder / f"result{len(self.asked)}{suffix}")


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Api]:
    folder = tmp_path / "documents"
    folder.mkdir()
    server = LocalServer(tmp_path / "data")
    client = Api(server.start(), folder.resolve())
    for service in (client.pdf, client.ocr):
        assert service is not None
        service.enabled = True
        monkeypatch.setattr(service, "submit", Mock(return_value=Mock(pk="a" * 32)))
    monkeypatch.setattr(client.ocr, "languages", lambda: ["eng", "hin", "hin+eng"])
    document_views.set_save_picker(client.save)
    yield client
    document_views.set_save_picker(None)
    pdf_views.print_pdf = None
    assert server.stop()


def test_pdf_options_are_checked_before_any_dialog(api: Api) -> None:
    first, second = api.document("a.pdf"), api.document("b.pdf")
    refused = [
        {"operation": "watermark"}, {"operation": "watermark", "text": "x" * 101},
        {"operation": "watermark", "text": " "},
        {"operation": "highlight", "text": "x" * 101}, {"operation": "note", "text": "x"}, {"operation": "delete"},
        {"operation": "note", "text": "x", "page": 0}, {"operation": "protect"}, {"operation": "number", "start": 0},
        {"operation": "protect", "password": "short"}, {"operation": "protect", "password": "भ" * 60},
        {"operation": "rotate", "angle": 90, "password": "long enough"}, {"operation": "split", "text": "x"},
        {"operation": "print"}, {"operation": "watermark", "text": "x", "stamp": "/etc/passwd"},
        {"operation": "delete", "pages": "1", "documents": [first, second]},
        {"operation": "note", "text": "x", "page": 1, "documents": [first, second]},
    ]
    for body in refused:
        assert api.post("/api/v1/pdf/run/", {"documents": [first], **body})[0] == 400, body
    assert api.asked == []


def test_a_batch_is_saved_as_zip_and_secrets_are_passed_apart(api: Api) -> None:
    documents = [api.document("a.pdf"), api.document("b.pdf")]
    body = {"operation": "protect", "documents": documents, "password": " long enough "}
    assert api.post("/api/v1/pdf/run/", body) == (202, {"selected": True, "job_id": "a" * 32})
    assert api.asked == [".zip"]
    _, operation, inputs, target, options, private = api.pdf.submit.call_args.args  # type: ignore[union-attr]
    assert (operation, len(inputs), target.suffix, options) == ("protect", 2, ".zip", {})
    assert private == {"password": " long enough "}


def test_print_gets_only_what_the_protected_reader_made(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    document, shown = api.document("a.pdf"), []
    monkeypatch.setattr(api.pdf, "printable", Mock(return_value=b"%PDF-pictures"))
    assert api.post("/api/v1/pdf/print/", {"document": document})[0] == 503
    pdf_views.print_pdf = lambda payload: shown.append(payload) is None
    assert api.post("/api/v1/pdf/print/", {"document": document}) == (200, {"printing": True})
    assert shown == [b"%PDF-pictures"]
    assert api.post("/api/v1/pdf/print/", {"document": "unknown"})[0] == 404
    assert api.post("/api/v1/pdf/print/", {"document": api.document("p.png")})[0] == 400
    assert api.post("/api/v1/pdf/print/", {"document": document, "path": "/etc/passwd"})[0] == 400
    assert api.post("/api/v1/pdf/print/", {"document": document}, token="0" * 64)[0] in (401, 403)
    monkeypatch.setattr(api.pdf, "printable", Mock(side_effect=JobFailed("encrypted")))
    status, reply = api.post("/api/v1/pdf/print/", {"document": document})
    assert (status, "encrypted" in json.dumps(reply)) == (422, True)
    monkeypatch.setattr(api.pdf, "printable", Mock(return_value=b"not a pdf"))
    assert api.post("/api/v1/pdf/print/", {"document": document})[0] == 429
    assert len(shown) == 1


def test_ocr_region_and_searchable_pdf(api: Api) -> None:
    body = {"document": api.document("p.png"), "language": "hin+eng"}
    whole = {"left": 0, "top": 0, "width": 1, "height": 1}
    for wrong in ({"left": 0.5}, {"width": 0}, {"left": -0.1}, {"top": "x"}, {"left": float("nan")}):
        assert api.post("/api/v1/ocr/run/", {**body, "region": {**whole, **wrong}})[0] == 400, wrong
    assert api.post("/api/v1/ocr/run/", {**body, "target": "/tmp/x.pdf"})[0] == 400  # noqa: S108
    part = {"left": 0.1, "top": 0.2, "width": 0.5, "height": 0.5}
    assert api.post("/api/v1/ocr/run/", {**body, "region": part})[0] == 202
    submit = api.ocr.submit  # type: ignore[union-attr]
    assert submit.call_args.args[5:] == (part, None)
    assert api.asked == []
    assert api.post("/api/v1/ocr/run/", {**body, "searchable": True})[0] == 202
    assert api.asked == [".pdf"]
    assert submit.call_args.args[6].name == "result1.pdf"
    document_views.set_save_picker(lambda _: None)
    assert api.post("/api/v1/ocr/run/", {**body, "searchable": True}) == (200, {"job_id": None})
    (api.folder / "taken.pdf").write_bytes(b"mine")
    document_views.set_save_picker(lambda _: str(api.folder / "taken.pdf"))
    assert api.post("/api/v1/ocr/run/", {**body, "searchable": True})[0] == 409
    assert (api.folder / "taken.pdf").read_bytes() == b"mine"


def test_the_ocr_workers_answer_is_not_trusted() -> None:
    good = {"text": "a", "truncated": False, "pages": 1, "confidence": 90, "doubtful": ["a"]}
    assert _checked_text(json.dumps(good).encode()) == good
    for wrong in ({"confidence": 101}, {"confidence": True}, {"doubtful": "a"}, {"doubtful": ["a" * 61]},
                  {"doubtful": ["a"] * 31}, {"doubtful": [1]}):
        with pytest.raises(JobFailed):
            _checked_text(json.dumps({**good, **wrong}).encode())
