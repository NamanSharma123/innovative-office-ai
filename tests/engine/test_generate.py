"""DOCX generation (P1-11): real engine, real HTTP, output parsed independently with python-docx (TEST-GEN)."""

import json
import zipfile
from pathlib import Path
from typing import Any

import docx
import pytest
from django.utils import timezone
from test_documents_api import App, app  # noqa: F401 - a fixture

from core import document_views
from core.private_dirs import ensure_private_directory
from engine.detect import Engine, detect
from engine.generate import ContentRefused, check_generated, docx_paragraphs, normalize_content
from engine.netguard import NetworkProtection
from engine.service import EngineService
from jobs import database
from jobs.manager import QueueFull
from jobs.models import Job, JobState
from jobs.registry import JobFailed

needs_engine = pytest.mark.skipif(detect().state != "available", reason="NOT RUN: supported LibreOffice not installed")
PATH = "/api/v1/generate/document/"
BODY = (
    "यह एक परीक्षण पत्र है।\r\n\r\n  Indented <b>&amp;</b> text\twith a tab\n"
    "http://192.0.2.1/x =HYPERLINK(\"x\") non\u2011breaking soft\u00adhyphen"
)


@needs_engine
def test_the_text_given_is_the_text_in_the_saved_docx(app: App) -> None:  # noqa: F811
    """TEST-GEN-01"""
    target = app.work / "पत्र.docx"
    document_views.set_save_picker(lambda suffix: str(target) if suffix == ".docx" else None)
    status, reply = app.call("POST", PATH, {"title": "  सूचना / Notice  ", "body": BODY})
    assert status == 202, reply
    job = app.finish(reply["job_id"])
    assert (job["state"], job["error_code"], job["kind"]) == ("succeeded", "", "document_generate")
    paragraphs = docx.Document(str(target)).paragraphs
    assert paragraphs[0].text == "सूचना / Notice" and paragraphs[0].style is not None
    assert paragraphs[0].style.name == "Title"
    assert [p.text for p in paragraphs[1:4]] == ["यह एक परीक्षण पत्र है।", "", "  Indented <b>&amp;</b> text with a tab"]
    assert len(paragraphs) == 5 and "=HYPERLINK" in paragraphs[4].text
    # The text is data: no hyperlink or field was made from it.
    assert not [r for r in docx.Document(str(target)).part.rels.values() if r.is_external]
    assert app.launched == [target.resolve()] and list(app.work.iterdir()) == [target]
    # The job record holds a reference, not the text.
    stored = json.dumps(Job.objects.get(pk=reply["job_id"]).params, ensure_ascii=False)
    assert "Notice" not in stored and "परीक्षण" not in stored


@needs_engine
def test_an_existing_file_is_kept_and_protection_is_required(app: App) -> None:  # noqa: F811
    """TEST-GEN-02"""
    target = app.work / "keep.docx"
    target.write_bytes(b"original")
    document_views.set_save_picker(lambda _: str(target))
    status, _ = app.call("POST", PATH, {"title": "T", "body": ""})
    assert status == 409 and target.read_bytes() == b"original"
    from engine import views

    assert views._service is not None
    views._service.network_protection = lambda: NetworkProtection("missing")  # type: ignore[method-assign]
    asked: list[str] = []
    document_views.set_save_picker(lambda suffix: asked.append(suffix) or None)
    status, _ = app.call("POST", PATH, {"title": "T", "body": "x"})
    assert status == 503 and asked == [] and Job.objects.count() == 0


@needs_engine
def test_bad_requests_are_refused_before_any_dialog(app: App) -> None:  # noqa: F811
    """TEST-GEN-03"""
    asked: list[str] = []
    document_views.set_save_picker(lambda suffix: asked.append(suffix) or None)
    for body in (
        {}, {"title": "T"}, {"title": " ", "body": ""}, {"title": 5, "body": ""}, {"title": "a\nb", "body": ""},
        {"title": "T", "body": "\x00"}, {"title": "T", "body": "x" * 20_001}, {"title": "x" * 201, "body": ""},
        {"title": "T", "body": "x", "path": "C:/a.docx"},
    ):
        assert app.call("POST", PATH, body)[0] == 400, body
    assert asked == []


def test_only_abandoned_text_is_dropped_and_a_refused_submit_keeps_none(tmp_path: Path) -> None:
    """TEST-GEN-06"""
    service = EngineService(Engine("missing"), tmp_path / "profiles", tmp_path)

    class Manager:
        refuse = False

        def submit(self, kind: str, params: dict[str, str]) -> Job:
            if self.refuse:
                raise QueueFull
            return Job.objects.create(id=params["content"], kind=kind, params=params, created_at=timezone.now())

    database.open_database(ensure_private_directory(tmp_path / "db"))
    try:
        manager: Any = Manager()
        waiting = service.submit_generation(manager, {"title": "a", "paragraphs": []}, tmp_path / "a.docx")
        cancelled = service.submit_generation(manager, {"title": "b", "paragraphs": []}, tmp_path / "b.docx")
        Job.objects.filter(pk=cancelled.pk).update(state=JobState.CANCELLED)
        manager.refuse = True
        with pytest.raises(QueueFull):
            service.submit_generation(manager, {"title": "c", "paragraphs": []}, tmp_path / "c.docx")
        assert list(service._contents) == [waiting.params["content"]]
    finally:
        database.configure(None)


def test_a_document_type_declaration_in_the_output_is_refused(tmp_path: Path) -> None:
    """TEST-GEN-07"""
    path = tmp_path / "out.docx"
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("word/document.xml", '<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>')
    with pytest.raises(JobFailed):
        docx_paragraphs(path)


def test_content_limits() -> None:
    """TEST-GEN-04"""
    assert normalize_content(" T ", "") == {"title": "T", "paragraphs": []}
    assert normalize_content("T", "a\rb\r\nc\td")["paragraphs"] == ["a", "b", "c d"]
    for title, body in (("T", "\n" * 500), ("T", "a\u2028b"), ("T", "\ud800"), ("T", "\uffff"), ("", "x")):
        with pytest.raises(ContentRefused):
            normalize_content(title, body)


def test_a_file_that_does_not_hold_the_requested_text_is_refused(tmp_path: Path) -> None:
    """TEST-GEN-05"""
    path = tmp_path / "out.docx"
    document = docx.Document()
    document.add_paragraph("Title")
    document.add_paragraph("body")
    document.save(str(path))
    check_generated(path, {"title": "Title", "paragraphs": ["body", ""]})
    with pytest.raises(JobFailed):
        check_generated(path, {"title": "Title", "paragraphs": ["other"]})
    path.write_bytes(b"not a package")
    with pytest.raises(JobFailed):
        check_generated(path, {"title": "Title", "paragraphs": []})
