"""Offline translation (TEST-TRN-01 on). Uses the real pinned models and a real worker process when they are present."""

import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from test_pdf import Client, client

from core import document_views
from engine import mac_documents, translate, translate_views
from jobs.models import Job
from jobs.registry import JobFailed

MODELS = Path(os.environ.get("IOAI_TRANSLATION_MODELS", r"D:\InnovativeOfficeAI_Data\models\translation\ct2"))
needs_models = pytest.mark.skipif(
    not all(translate.verified(MODELS, name) for name in translate.MODELS),
    reason="NOT RUN: the translation models are not on this computer",
)

__all__ = ["client"]


def test_sentences_are_split_without_cutting_at_abbreviations() -> None:
    """TEST-TRN-01"""
    assert translate.sentences("Pay Rs. 45,000 to Dr. A. Rao. Then close the file! क्या यह ठीक है? हाँ।") == [
        "Pay Rs. 45,000 to Dr. A. Rao.", "Then close the file!", "क्या यह ठीक है?", "हाँ।",
    ]
    assert translate.sentences("   ") == []
    long = translate.sentences("word " * 130)
    assert [len(part.split()) for part in long] == [60, 60, 10]


def test_numbers_are_compared_across_digit_styles() -> None:
    """TEST-TRN-02"""
    assert translate.numbers("Rs. 45,000 on 26 January") == translate.numbers("२६ जनवरी को ४५,००० रुपये")
    assert translate.numbers("45,000") != translate.numbers("4,500")


def test_only_the_pinned_files_are_accepted(tmp_path: Path) -> None:
    """TEST-TRN-03: a missing, partial or substituted model is never loaded."""
    assert not translate.verified(tmp_path, "en-hi")
    assert not translate.verified(tmp_path, "../en-hi")
    folder = tmp_path / "en-hi"
    folder.mkdir()
    for name in translate.MODELS["en-hi"]:
        (folder / name).write_bytes(b"not the published file")
    assert not translate.verified(tmp_path, "en-hi")
    params = {"models": str(tmp_path), "direction": "en-hi", "text": "Hello.", "staging": str(tmp_path)}
    with pytest.raises(JobFailed) as refused:
        translate.translate(params, tmp_path, lambda _: None)
    assert refused.value.code == "translation_unavailable"
    with pytest.raises(JobFailed) as too_long:
        translate.translate({**params, "text": "a" * (translate.MAX_TEXT + 1)}, tmp_path, lambda _: None)
    assert too_long.value.code == "input_too_large"
    assert not (tmp_path / "result.json").exists()


@needs_models
def test_one_changed_byte_stops_a_real_model(tmp_path: Path) -> None:
    """TEST-TRN-04"""
    shutil.copytree(MODELS / "hi-en", tmp_path / "hi-en")
    assert translate.verified(tmp_path, "hi-en")
    with (tmp_path / "hi-en" / "model.bin").open("r+b") as handle:
        handle.seek(1000)
        byte = handle.read(1)
        handle.seek(1000)
        handle.write(bytes([byte[0] ^ 1]))
    assert not translate.verified(tmp_path, "hi-en")


def test_without_the_add_on_nothing_is_offered_or_run(client: Client) -> None:
    """TEST-TRN-05"""
    assert translate_views._service is not None
    translate_views._service.models = client.folder / "missing-packs"
    assert client.call("GET", "/api/v1/translate/") == (200, {
        "directions": [], "max_characters": translate.MAX_TEXT, "documents": sys.platform == "darwin",
        "pdf": mac_documents.available()})
    status, reply = client.call("POST", "/api/v1/translate/run/", {"direction": "en-hi", "text": "Hello."})
    assert (status, reply["reason"]) == (409, "translation_unavailable")
    for body in (
        {"direction": "en-fr", "text": "x"}, {"direction": "en-hi", "text": "   "}, {"direction": "en-hi"},
        {"direction": "en-hi", "text": "a" * (translate.MAX_TEXT + 1)},
        {"direction": "en-hi", "text": "x", "models": str(client.folder)},
    ):
        assert client.call("POST", "/api/v1/translate/run/", body)[0] == 400, body
    assert client.call("GET", f"/api/v1/translate/result/{'0' * 32}/")[0] == 404


@needs_models
def test_a_real_translation_over_http_leaves_no_text_behind(client: Client) -> None:
    """TEST-TRN-06: real models, real worker; the words are in neither the job record, the logs nor a temporary file."""
    service = translate_views._service
    assert service is not None
    service.models = MODELS
    assert client.call("GET", "/api/v1/translate/")[1]["directions"] == ["en-hi", "hi-en"]
    marker = "Zanzibar"
    text = f"This office will remain closed on 26 January.\n\nSend the file to {marker}."
    status, started = client.call("POST", "/api/v1/translate/run/", {"direction": "en-hi", "text": text})
    assert status == 202, started
    job = client.finish(started["job_id"])
    assert job.state == "succeeded", job.error_code
    status, result = client.call("GET", f"/api/v1/translate/result/{started['job_id']}/")
    assert status == 200 and "कार्यालय" in result["text"] and result["numbers_differ"] is False
    assert result["text"].split("\n")[1] == ""  # line breaks are kept
    record = Job.objects.get(pk=started["job_id"])
    assert marker not in f"{record.params}{record.result}"
    for path in client.data.rglob("*"):
        if path.is_file() and path.name != "instance.lock":  # locked by the running application, and empty
            assert marker.encode() not in path.read_bytes(), path.name


@needs_models
def test_hindi_to_english_and_cancel(client: Client) -> None:
    """TEST-TRN-07"""
    service = translate_views._service
    assert service is not None
    service.models = MODELS
    status, started = client.call("POST", "/api/v1/translate/run/", {"direction": "hi-en", "text": "यह कार्यालय बंद है।"})
    assert status == 202
    assert client.finish(started["job_id"]).state == "succeeded"
    assert "office" in client.call("GET", f"/api/v1/translate/result/{started['job_id']}/")[1]["text"].lower()
    long = "The meeting will be held on Monday. " * 130
    status, started = client.call("POST", "/api/v1/translate/run/", {"direction": "en-hi", "text": long})
    assert status == 202
    client.call("POST", f"/api/v1/jobs/{started['job_id']}/cancel/")
    assert client.finish(started["job_id"]).state == "cancelled"
    assert client.call("GET", f"/api/v1/translate/result/{started['job_id']}/")[0] == 404
    assert threading.active_count() < 50


@needs_models
def test_a_whole_document_is_translated_in_the_container(client: Client) -> None:
    """TEST-TRN-13: a picked DOCX and TXT with the real models; formats are kept and the original is not touched."""
    from docx import Document

    service, url = translate_views._service, "/api/v1/translate/document/"
    assert service is not None
    service.models = MODELS
    assert service.documents, "the parser boundary is not verified on this computer"
    source, plain, broken = (client.folder / name for name in ("notice.docx", "notice.txt", "broken.docx"))
    document = Document()
    document.add_heading("Holiday notice", 1)
    document.add_paragraph("The office will be closed on 26 January.")
    document.add_paragraph("")
    document.add_paragraph("Bring your card.", style="List Bullet")
    document.save(str(source))
    plain.write_text("This is a book.\n\nThis is a school.", encoding="utf-8")
    broken.write_bytes(b"not a document")
    before = source.read_bytes()

    def run(path: Path) -> tuple[Job, dict[str, Any]]:
        document_views.set_translation_picker(lambda: str(path))
        status, started = client.call("POST", url, {"direction": "en-hi"})
        assert status == 202, started
        job = client.finish(started["job_id"])
        return job, client.call("GET", f"/api/v1/translate/result/{started['job_id']}/")[1]

    try:
        job, found = run(source)
        assert job.state == "succeeded", job.error_code
        lines = found["text"].split("\n")
        assert [bool(line) for line in lines] == [True, True, False, True]
        assert all(max(line) >= "\u0900" for line in lines if line) and not found["numbers_differ"]
        assert source.read_bytes() == before
        target = client.folder / "translated.docx"
        document_views.set_save_picker(lambda _suffix: str(target))
        body = {"format": "docx", "text": found["text"], "job_id": job.pk}
        assert client.call("POST", "/api/v1/translate/save/", body)[0] == 200
        styles = [item.style.name for item in Document(str(target)).paragraphs]
        assert styles == ["Heading 1", "Normal", "Normal", "List Bullet"]
        assert len(run(plain)[1]["text"].split("\n")) == 3
        assert run(broken)[0].error_code == "unreadable_document"
    finally:
        document_views.set_translation_picker(None)


def test_a_translation_is_saved_as_text_or_word_and_never_replaces_a_file(client: Client) -> None:
    """TEST-TRN-20: saved files are read back with other libraries; Hindi survives; bad requests are refused."""
    from docx import Document

    from core import document_views

    text = "यह एक परीक्षण है।\nSecond line 42"
    for suffix, name in ((".txt", "out.txt"), (".docx", "out.docx")):
        target = client.folder / name
        document_views.set_save_picker(lambda wanted, target=target: str(target))
        status, reply = client.call("POST", "/api/v1/translate/save/", {"format": suffix[1:], "text": text})
        assert (status, reply) == (200, {"saved": True, "name": name})
        if suffix == ".txt":
            assert "यह एक परीक्षण है।" in target.read_text(encoding="utf-8-sig")
        else:
            body = "\n".join(paragraph.text for paragraph in Document(str(target)).paragraphs)
            assert "यह एक परीक्षण है।" in body and "Second line 42" in body
        before = target.read_bytes()
        assert client.call("POST", "/api/v1/translate/save/", {"format": suffix[1:], "text": text})[0] == 409
        assert target.read_bytes() == before
    for body in (
        {"format": "xlsx", "text": text}, {"format": "txt", "text": "   "}, {"format": "txt"},
        {"format": "txt", "text": text, "path": "C:/x.txt"},
    ):
        assert client.call("POST", "/api/v1/translate/save/", body)[0] == 400, body
    document_views.set_save_picker(lambda suffix: None)
    assert client.call("POST", "/api/v1/translate/save/", {"format": "txt", "text": text})[1] == {
        "saved": False, "name": None,
    }


def test_document_paragraphs_keep_their_place_and_fixed_formats(tmp_path: Path) -> None:
    """TEST-TRN-10: what is read from a DOCX, and what the saved DOCX looks like. No translation here."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    from engine.extract import paragraphs
    from engine.text_documents import write_formatted_docx

    original = Document()
    original.add_heading("Leave rules", 1)
    middle = original.add_paragraph()
    middle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    middle.add_run("All bold").bold = True
    original.add_paragraph("")
    original.add_paragraph("First point", style="List Bullet")
    mixed = original.add_paragraph("Partly ")
    mixed.add_run("bold").bold = True
    path = tmp_path / "in.docx"
    original.save(str(path))
    found = paragraphs(path, 1000)
    assert found == [("Leave rules", "h1||"), ("All bold", "|center|b"), ("", "||"), ("First point", "bullet||"),
                     ("Partly bold", "||")]
    write_formatted_docx("एक\nदो\n\nतीन\nचार", [style for _, style in found], tmp_path / "out.docx")
    made = Document(str(tmp_path / "out.docx")).paragraphs
    assert [item.style.name for item in made] == ["Heading 1", "Normal", "Normal", "List Bullet", "Normal"]
    assert made[1].alignment == WD_ALIGN_PARAGRAPH.CENTER and made[1].runs[0].bold is True
    assert [item.text for item in made] == ["एक", "दो", "", "तीन", "चार"]
    for bad in (["h1||"], ["h9||"] * 5):
        with pytest.raises(ValueError):
            write_formatted_docx("एक\nदो\n\nतीन\nचार", bad, tmp_path / "bad.docx")


def test_unsuitable_documents_are_refused_whole(tmp_path: Path) -> None:
    """TEST-TRN-11: too long, empty, damaged, wrong type, and XML that declares entities."""
    import zipfile

    from engine.extract import paragraphs

    entity = (b'<!DOCTYPE x [<!ENTITY a "aaaa">]>'
              b'<w:document xmlns:w="w"><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:document>')
    with zipfile.ZipFile(tmp_path / "entity.docx", "w") as archive:
        archive.writestr("word/document.xml", entity)
    (tmp_path / "long.txt").write_text("word " * 100, encoding="utf-8")
    (tmp_path / "empty.txt").write_text(" \n ", encoding="utf-8")
    (tmp_path / "junk.docx").write_bytes(b"junk")
    (tmp_path / "a.pdf").write_bytes(b"%PDF-")
    for name, code in (("entity.docx", "unreadable_document"), ("long.txt", "input_too_large"),
                       ("empty.txt", "no_text"), ("junk.docx", "unreadable_document"), ("a.pdf", "unsupported_type")):
        with pytest.raises(JobFailed) as refused:
            paragraphs(tmp_path / name, 100)
        assert refused.value.code == code, name


def test_document_and_save_requests_are_checked(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-TRN-12: a picked file of another type or a body naming a path is refused; formats never cross the API."""
    from docx import Document

    service, url = translate_views._service, "/api/v1/translate/document/"
    assert service is not None
    monkeypatch.setattr(type(service), "directions", lambda _self: ["en-hi"])
    monkeypatch.setattr(type(service), "documents", property(lambda _self: True))
    wrong = client.folder / "a.pdf"
    wrong.write_bytes(b"%PDF-")
    choice: list[str | None] = [None]
    document_views.set_translation_picker(lambda: choice[0])
    try:
        assert client.call("POST", url, {"direction": "en-hi"})[1]["selected"] is False
        choice[0] = str(wrong)
        assert client.call("POST", url, {"direction": "en-hi"})[0] == 400
        for body in ({}, {"direction": "xx"}, {"direction": "en-hi", "path": str(wrong)}):
            assert client.call("POST", url, body)[0] == 400
        assert client.call("POST", url, {"direction": "hi-en"})[0] == 409
    finally:
        document_views.set_translation_picker(None)
    job = "a" * 32
    service._results[job] = {"text": "एक\nदो", "numbers_differ": False, "source": "One\nTwo",
                             "formats": ["h1||", "||i"]}
    status, result = client.call("GET", f"/api/v1/translate/result/{job}/")
    assert status == 200 and result == {"text": "एक\nदो", "numbers_differ": False, "source": "One\nTwo"}
    for name, text, styles in (("same.docx", "एक बदला\nदो", ["Heading 1", "Normal"]),
                               ("joined.docx", "एक दो", ["Normal"])):
        document_views.set_save_picker(lambda _suffix, name=name: str(client.folder / name))
        body = {"format": "docx", "text": text, "job_id": job}
        assert client.call("POST", "/api/v1/translate/save/", body) == (200, {"saved": True, "name": name})
        assert [item.style.name for item in Document(str(client.folder / name)).paragraphs] == styles
