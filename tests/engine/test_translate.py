"""Offline translation (TEST-TRN-01 on). Uses the real pinned models and a real worker process when they are present."""

import os
import shutil
import threading
from pathlib import Path

import pytest
from test_pdf import Client, client

from engine import translate, translate_views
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
    assert client.call("GET", "/api/v1/translate/") == (200, {"directions": [], "max_characters": translate.MAX_TEXT})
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
