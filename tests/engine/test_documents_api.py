"""Document API over real HTTP with the real engine (TEST-ENG-06). Skips are NOT RUN.

The save and open dialogs are replaced by functions here (the real dialogs are driven in tests/native), and
these tests record the editor launch instead of opening a window; tests/engine/test_editor_window.py opens it.
"""

import http.client
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import docx
import pytest

from core import document_views, runtime
from engine.adapter import check_package
from engine.detect import Engine, detect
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
    views._service._launcher = lambda _engine, _profile, path: instance.launched.append(path)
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
    assert status == 200 and [set(item) for item in listed] == [{"id", "name", "opened_at"}]
    assert listed[0]["name"] == target.name
    everything = json.dumps([job, listed, body], ensure_ascii=False)
    assert app.work.name not in everything
    assert list((app.data / "tmp").iterdir()) == [], "the private work folder is removed"
    assert list(app.work.iterdir()) == [target], "no partial files are left beside the output"
    status, reopened = app.call("POST", "/api/v1/documents/open/", {"recent_id": listed[0]["id"]})
    assert (status, reopened) == (200, {"opened": True, "name": target.name})
    assert len(app.launched) == 2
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
    assert app.call("POST", "/api/v1/documents/open/") == (200, {"opened": True, "name": "पत्र.docx"})
    assert app.launched == [source.resolve()] and source.read_bytes() == before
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
        assert app.call("GET", "/api/v1/engine/") == (200, {"state": "missing", "version": None})
        document_views.set_save_picker(lambda _: str(tmp_path / "a.docx"))
        assert app.call("POST", "/api/v1/documents/create/", {"type": "writer"})[0] == 503
        assert app.call("POST", "/api/v1/documents/open/")[0] == 503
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
