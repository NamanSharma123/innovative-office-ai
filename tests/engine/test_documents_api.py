"""Document API over real HTTP with the real engine (TEST-ENG-06). Skips are NOT RUN.

The save and open dialogs are replaced by functions here (the real dialogs are driven in tests/native), and
these tests record the editor launch instead of opening a window; tests/engine/test_editor_window.py opens it.
"""

import http.client
import json
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import docx
import pytest
from test_validator_macros import macro_files  # noqa: F401 - a fixture

from core import document_views, runtime
from core.document_access import AccessError
from engine.adapter import check_package
from engine.detect import Engine, detect
from engine.netguard import NetworkProtection
from engine.service import CREATE_KIND
from ioai_launcher.server import LocalServer
from jobs.models import Job, JobState, RecentFile

pytestmark = pytest.mark.skipif(detect().state != "available", reason="NOT RUN: supported LibreOffice not installed")


class App:
    def __init__(self, server: LocalServer, session: runtime.Session, data: Path, work: Path) -> None:
        self.server, self.session, self.data, self.work = server, session, data, work
        self.launched: list[Path] = []

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", self.session.port, timeout=30)
        headers = {"Authorization": f"Bearer {self.session.token}"}
        payload = None
        if method == "POST":
            headers |= {"Origin": self.session.origin, "Content-Type": "application/json"}
            payload = json.dumps({} if body is None else body).encode()
        connection.request(method, path, body=payload, headers=headers)
        response = connection.getresponse()
        result = json.loads(response.read())
        connection.close()
        return response.status, result

    def finish(self, job_id: str) -> Any:
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            status, job = self.call("GET", f"/api/v1/jobs/{job_id}/")
            assert status == 200
            if job["state"] not in ("queued", "running"):
                return job
            time.sleep(0.1)
        raise AssertionError("job did not finish")


@pytest.fixture
def app(tmp_path: Path) -> Iterator[App]:
    work = tmp_path / "मेरे दस्तावेज़"
    work.mkdir()
    server = LocalServer(tmp_path / "data")
    session = server.start()
    instance = App(server, session, tmp_path / "data", work)
    assert server.storage is not None
    from engine import views

    assert views._service is not None
    views._service._launcher = lambda _engine, _profile, path, *_: instance.launched.append(path)
    # These tests open only documents they generate themselves. The product default is tested separately.
    views._service.opening_enabled = True
    # Network protection is a separate gate with its own tests (test_netguard.py). Here it is declared verified.
    views._service.network_protection = lambda: NetworkProtection("protected")  # type: ignore[method-assign]
    try:
        yield instance
    finally:
        document_views.set_save_picker(None)
        document_views.set_file_picker(None)
        assert server.stop()


@pytest.mark.parametrize(("kind", "suffix"), [("writer", ".docx"), ("sheets", ".xlsx"), ("slides", ".pptx")])
def test_create_saves_a_real_file_opens_it_and_lists_it(app: App, kind: str, suffix: str) -> None:
    target = app.work / f"रिपोर्ट {kind}{suffix}"
    document_views.set_save_picker(lambda wanted: str(target) if wanted == suffix else None)
    status, engine = app.call("GET", "/api/v1/engine/")
    assert (status, engine["state"]) == (200, "available") and engine["version"].startswith("26.8.")
    status, body = app.call("POST", "/api/v1/documents/create/", {"type": kind})
    assert status == 202 and body["selected"] is True
    job = app.finish(body["job_id"])
    assert (job["state"], job["error_code"], job["notice"]) == ("succeeded", "", "")
    check_package(target, kind)
    assert app.launched == [target.resolve()]
    status, listed = app.call("GET", "/api/v1/documents/recent/")
    assert status == 200 and [set(item) for item in listed] == [{"id", "name", "opened_at", "size", "modified_at"}]
    assert listed[0]["name"] == target.name
    everything = json.dumps([job, listed, body], ensure_ascii=False)
    assert app.work.name not in everything
    assert list((app.data / "tmp").iterdir()) == [], "the private work folder is removed"
    assert list(app.work.iterdir()) == [target], "no partial files are left beside the output"
    status, reopened = app.call("POST", "/api/v1/documents/open/", {"recent_id": listed[0]["id"]})
    assert status == 200 and reopened["opened"] is True and reopened["name"] == target.name
    assert reopened["session_id"].startswith("session-")
    # The editor gets the PRIVATE WORKING COPY, not the user's file.
    assert len(app.launched) == 2 and app.launched[1] != target.resolve() and app.launched[1].name == target.name
    assert app.launched[1].parent.parent.parent == app.data / "workcopies"
    print(kind, {k: v for k, v in Job.objects.get(pk=body["job_id"]).result.items() if k.endswith("_ms")})


def test_an_existing_file_is_never_replaced(app: App) -> None:
    target = app.work / "keep.docx"
    target.write_bytes(b"the user's original")
    document_views.set_save_picker(lambda _: str(target))
    status, body = app.call("POST", "/api/v1/documents/create/", {"type": "writer"})
    assert (status, body["code"]) == (409, "conflict") and Job.objects.count() == 0
    # It appears after the dialog, while the engine is working.
    target.unlink()
    status, body = app.call("POST", "/api/v1/documents/create/", {"type": "writer"})
    assert status == 202
    target.write_bytes(b"the user's original")
    job = app.finish(body["job_id"])
    assert (job["state"], job["error_code"]) == ("failed", "target_exists")
    assert target.read_bytes() == b"the user's original" and app.launched == []


def test_unsafe_destinations_and_bad_requests_are_refused(app: App) -> None:
    chosen = {
        "wrong type": app.work / "a.pdf",
        "missing folder": app.work / "absent" / "a.docx",
        "network": Path(r"\\192.0.2.1\share\a.docx"),
        "traversal": str(app.work) + r"\..\a.docx",
        "stream": str(app.work / "a.txt") + r":x.docx",
        "device": app.work / "CON.docx",
    }
    for label, path in chosen.items():
        document_views.set_save_picker(lambda _, value=str(path): value)
        status, _ = app.call("POST", "/api/v1/documents/create/", {"type": "writer"})
        assert status == 400, label
    for body in ({}, {"type": "exe"}, {"type": "writer", "path": "C:/x.docx"}, [1]):
        assert app.call("POST", "/api/v1/documents/create/", body)[0] == 400, body
    for body in ({"path": "C:/x.docx"}, {"recent_id": 0}, {"recent_id": "x"}):
        assert app.call("POST", "/api/v1/documents/open/", body)[0] == 400, body
    assert app.call("POST", "/api/v1/documents/open/", {"recent_id": 999})[0] == 404
    assert Job.objects.count() == 0 and app.launched == [] and list(app.work.iterdir()) == []


def test_open_uses_only_the_picked_file_and_rechecks_recent_ones(app: App) -> None:
    source = app.work / "पत्र.docx"
    document = docx.Document()
    document.add_paragraph("नमस्ते")
    document.save(str(source))
    before = source.read_bytes()
    document_views.set_file_picker(lambda: None)
    assert app.call("POST", "/api/v1/documents/open/") == (200, {"opened": False, "name": None})
    document_views.set_file_picker(lambda: str(source))
    status, reply = app.call("POST", "/api/v1/documents/open/")
    assert (status, reply["opened"], reply["name"]) == (200, True, "पत्र.docx")
    assert len(app.launched) == 1 and app.launched[0] != source.resolve() and app.launched[0].read_bytes() == before
    assert source.read_bytes() == before
    entry = RecentFile.objects.get()
    source.unlink()
    status, body = app.call("POST", "/api/v1/documents/open/", {"recent_id": entry.pk})
    assert (status, body["code"]) == (404, "not_found") and len(app.launched) == 1


def test_a_missing_engine_is_reported_and_nothing_is_offered(tmp_path: Path) -> None:
    """TEST-UI-05: real detection over an empty location, not a mocked success."""
    assert detect([tmp_path / "nowhere"]) == Engine("missing")
    server = LocalServer(tmp_path / "data")
    server.start()
    try:
        from engine import views

        assert views._service is not None and server.session is not None
        views._service.engine = detect([tmp_path / "nowhere"])
        app = App(server, server.session, tmp_path / "data", tmp_path)
        status, engine = app.call("GET", "/api/v1/engine/")
        # The protection state depends on the firewall of the machine running the test, so only its vocabulary is fixed.
        protection = engine.pop("network_protection")
        assert protection in {"protected", "missing", "ineffective", "unknown", "unsupported"}
        assert (status, engine) == (200, {"state": "missing", "version": None, "opening_enabled": False})
        document_views.set_save_picker(lambda _: str(tmp_path / "a.docx"))
        assert app.call("POST", "/api/v1/documents/create/", {"type": "writer"})[0] == 503
        assert app.call("POST", "/api/v1/documents/open/")[0] == 403
    finally:
        document_views.set_save_picker(None)
        assert server.stop()


def test_a_queued_creation_is_not_started_after_a_restart(app: App) -> None:
    from django.utils import timezone

    assert app.server.storage is not None and app.server.storage.manager is not None
    manager = app.server.storage.manager
    assert manager.kinds[CREATE_KIND].resumable is False
    assert manager.stop()
    Job.objects.create(
        id="9" * 32, kind=CREATE_KIND, state=JobState.QUEUED, created_at=timezone.now(),
        params={"type": "writer", "target": str(app.work / "later.docx")},
    )
    manager._recover()
    job = Job.objects.get(pk="9" * 32)
    assert (job.state, job.error_code) == (JobState.FAILED, "interrupted")
    assert list(app.work.iterdir()) == []


def test_the_product_cannot_open_user_files_or_recent_ones(tmp_path: Path) -> None:
    """TEST-SEC-25: the shipped default, over real HTTP, with a synthetic document already in Recent."""
    from engine import service as engine_service
    from engine import views
    from jobs import recent

    assert engine_service.OPENING_USER_FILES_ENABLED is False
    source = tmp_path / "synthetic.docx"
    document = docx.Document()
    document.save(str(source))
    server = LocalServer(tmp_path / "data")
    session = server.start()
    try:
        assert views._service is not None and views._service.opening_enabled is False
        launched: list[Path] = []
        views._service._launcher = lambda _engine, _profile, path, *_: launched.append(path)
        dialogs: list[int] = []
        document_views.set_file_picker(lambda: dialogs.append(1) or str(source))  # type: ignore[func-returns-value]
        recent.record_opened(source)
        app = App(server, session, tmp_path / "data", tmp_path)
        entry = app.call("GET", "/api/v1/documents/recent/")[1][0]
        assert app.call("GET", "/api/v1/engine/")[1]["opening_enabled"] is False
        for body in ({}, {"recent_id": entry["id"]}):
            status, reply = app.call("POST", "/api/v1/documents/open/", body)
            assert (status, reply["code"]) == (403, "forbidden"), body
        for method in (views._service.open_in_editor, views._service.open_recent):
            with pytest.raises(AccessError, match="opening_disabled"):
                method(source if method == views._service.open_in_editor else entry["id"])  # type: ignore[arg-type]
        assert launched == [] and dialogs == [], "no editor and no file dialog"
    finally:
        document_views.set_file_picker(None)
        assert server.stop()


def test_nothing_in_the_product_turns_opening_on() -> None:
    """TEST-SEC-25: only the constant and its copy in the constructor assign the switch."""
    root = Path(__file__).resolve().parents[2] / "apps"
    assignments = [
        (path.name, line.strip())
        for path in [*root.glob("backend/**/*.py"), *root.glob("desktop/**/*.py")]
        for line in path.read_text(encoding="utf-8").splitlines()
        if re.search(r"(?i)\bopening(_user_files)?_enabled\s*=(?!=)", line)
        and "serializers." not in line
    ]
    assert sorted(assignments) == [
        ("service.py", "OPENING_USER_FILES_ENABLED = False"),
        ("service.py", "self.opening_enabled = OPENING_USER_FILES_ENABLED"),
    ]



def test_a_hostile_document_is_refused_with_reasons_and_never_reaches_the_editor(app: App) -> None:
    """TEST-VAL-28: HTTP 422 with plain reasons; the original is untouched; nothing is launched or remembered."""
    from link_fixtures import FIXTURES

    hostile = FIXTURES["pptx-media"][1](app.work, "http://192.0.2.1:9/clip")
    before = hostile.read_bytes()
    document_views.set_file_picker(lambda: str(hostile))
    status, reply = app.call("POST", "/api/v1/documents/open/", {})
    assert status == 422 and reply["code"] == "document_rejected"
    assert reply["reasons"] and all(isinstance(reason, str) for reason in reply["reasons"])
    assert set(reply) == {"code", "message", "request_id", "reasons"}
    assert str(app.work) not in json.dumps(reply) and hostile.name not in json.dumps(reply)
    assert app.launched == [] and not RecentFile.objects.exists()
    assert hostile.read_bytes() == before
    assert not list((app.data / "tmp").glob("validate-*")), "private copy was left behind"


def test_a_clean_document_opens_a_private_working_copy_and_the_original_is_untouched(app: App) -> None:
    """TEST-VAL-29 / TEST-WC-40: the editor receives the working copy; the original is only read."""
    clean = app.work / "clean.docx"
    document = docx.Document()
    document.add_paragraph("synthetic")
    document.save(str(clean))
    before = (clean.read_bytes(), clean.stat().st_mtime_ns)
    document_views.set_file_picker(lambda: str(clean))
    status, reply = app.call("POST", "/api/v1/documents/open/", {})
    assert status == 200 and reply["opened"] is True
    assert len(app.launched) == 1 and app.launched[0].read_bytes() == before[0] and app.launched[0] != clean.resolve()
    assert (clean.read_bytes(), clean.stat().st_mtime_ns) == before
    assert not list((app.data / "tmp").glob("validate-*"))
    status, sessions = app.call("GET", "/api/v1/documents/sessions/")
    assert status == 200 and [(x["id"], x["state"], x["name"]) for x in sessions] == [
        (reply["session_id"], "clean", "clean.docx")
    ]
    assert str(app.work) not in json.dumps(sessions)


def test_the_whole_edit_and_save_back_flow_over_http(app: App) -> None:
    """TEST-WC-41: open, edit the copy, conflict, explicit replace, save as, discard: every step over real HTTP."""
    original = app.work / "report.docx"
    document = docx.Document()
    document.add_paragraph("first")
    document.save(str(original))
    document_views.set_file_picker(lambda: str(original))
    session_id = app.call("POST", "/api/v1/documents/open/", {})[1]["session_id"]
    base = f"/api/v1/documents/sessions/{session_id}"
    copy = app.launched[0]
    assert app.call("POST", f"{base}/save-back/", {}) == (200, {"done": False, "result": "nothing_to_save"})
    edited = docx.Document(str(copy))
    edited.add_paragraph("second")
    edited.save(str(copy))
    assert app.call("GET", "/api/v1/documents/sessions/")[1][0]["state"] == "edited"
    # someone else changes the original: a conflict, nothing is written
    other = docx.Document()
    other.add_paragraph("theirs")
    other.save(str(original))
    theirs = original.read_bytes()
    status, reply = app.call("POST", f"{base}/save-back/", {})
    assert status == 409 and reply["reason"] == "original_changed" and original.read_bytes() == theirs
    assert app.call("GET", "/api/v1/documents/sessions/")[1][0]["state"] == "conflict"
    # Save As to a new name, through the dialog
    target = app.work / "copy-of-report.docx"
    document_views.set_save_picker(lambda wanted: str(target) if wanted == ".docx" else None)
    status, reply = app.call("POST", f"{base}/save-as/", {})
    assert (status, reply) == (200, {"done": True, "result": "saved", "name": target.name})
    assert target.read_bytes() == copy.read_bytes() and original.read_bytes() == theirs
    document_views.set_save_picker(lambda _: str(target))
    assert app.call("POST", f"{base}/save-as/", {})[1]["reason"] == "target_exists"
    # the user chooses to replace their changed original
    status, reply = app.call("POST", f"{base}/save-back/", {"replace_modified_original": True})
    assert (status, reply) == (200, {"done": True, "result": "saved"}) and original.read_bytes() == copy.read_bytes()
    # discard needs confirmation
    assert app.call("POST", f"{base}/discard/", {})[1]["reason"] == "confirmation_required"
    assert app.call("POST", f"{base}/discard/", {"confirm": True})[1] == {"done": True, "result": "discarded"}
    assert app.call("GET", "/api/v1/documents/sessions/")[1] == []
    assert app.call("POST", f"{base}/save-back/", {})[0] == 404
    assert app.call("POST", "/api/v1/documents/sessions/session-zz/bogus/", {})[0] == 404


def test_a_macro_document_opens_and_its_macros_are_reported_not_run(
    app: App, macro_files: Path  # noqa: F811
) -> None:
    """TEST-MAC-30: over HTTP; the Macro Manager data; the editor is told to open the working copy."""
    original = app.work / "book.ods"
    original.write_bytes((macro_files / "macro.ods").read_bytes())
    document_views.set_file_picker(lambda: str(original))
    status, reply = app.call("POST", "/api/v1/documents/open/", {})
    assert status == 200
    summary = app.call("GET", "/api/v1/documents/sessions/")[1][0]
    assert summary["macros_bearing"] is True and summary["macro_parts"] >= 1 and summary["macros_signed"] is False
    assert reply["session_id"] == summary["id"]
    status, inventory = app.call("GET", f"/api/v1/documents/sessions/{summary['id']}/macros/")
    assert status == 200 and inventory["bearing"] is True and inventory["signed"] is False
    assert {"Basic/Standard/Module1.xml"} <= {part["name"] for part in inventory["parts"]}
    assert all(set(part) == {"name", "kind", "size", "sha256"} for part in inventory["parts"])
    assert app.call("GET", "/api/v1/documents/sessions/session-" + "0" * 32 + "/macros/")[0] == 404
    status, policy = app.call("GET", "/api/v1/macros/policy/")
    assert status == 200 and policy["execution_enabled"] is False and policy["mode"] == "disabled"
    assert [m["id"] for m in policy["modes"] if m["available"]] == ["disabled"]



@pytest.mark.parametrize("state", ["missing", "ineffective", "unknown"])
def test_creating_a_document_is_refused_without_verified_network_protection(app: App, state: str) -> None:
    """TEST-NET-17 (owner decision 2026-12-02): a blank document needs protection too; no dialog, no job, no file."""
    from engine import views

    assert views._service is not None
    views._service.network_protection = lambda: NetworkProtection(state)  # type: ignore[method-assign]
    shown: list[int] = []
    document_views.set_save_picker(lambda wanted: shown.append(1) or str(app.work / "x.docx"))  # type: ignore[func-returns-value]
    status, reply = app.call("POST", "/api/v1/documents/create/", {"type": "writer"})
    assert status == 503 and reply["code"] == "unavailable"
    assert shown == [] and app.launched == [] and not Job.objects.exists() and list(app.work.iterdir()) == []
    status, engine = app.call("GET", "/api/v1/engine/")
    assert engine["network_protection"] == state


def test_a_file_created_just_before_protection_was_lost_is_not_opened(app: App) -> None:
    """TEST-NET-18: the check is repeated at the moment of launch, so a lapse between request and launch refuses."""
    from engine import views

    assert views._service is not None
    views._service.network_protection = lambda: NetworkProtection("ineffective")  # type: ignore[method-assign]
    target = app.work / "late.docx"
    docx.Document().save(str(target))
    with pytest.raises(AccessError, match="network_protection_missing"):
        views._service._launch(target)
    assert app.launched == []
