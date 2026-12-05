"""Job API over a real socket against a real database and job service (TEST-JOB-02)."""

import http.client
import json
import re
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.test import Client

from core import runtime
from ioai_launcher.server import LocalServer, StartupError
from jobs.models import Job


class Api:
    def __init__(self, session: runtime.Session) -> None:
        self.session = session

    def call(self, method: str, path: str, token: str | None = None, **headers: str) -> tuple[int, Any, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", self.session.port, timeout=10)
        sent = {"Authorization": f"Bearer {self.session.token if token is None else token}", **headers}
        if method == "POST":
            sent = {"Origin": self.session.origin, "Content-Type": "application/json", **sent}
        connection.request(method, path, body="{}" if method == "POST" else None, headers=sent)
        response = connection.getresponse()
        body = json.loads(response.read())
        connection.close()
        return response.status, body, response.headers


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[LocalServer, Api, Path]]:
    data = tmp_path / "data folder"
    instance = LocalServer(data)
    session = instance.start()
    yield instance, Api(session), data
    assert instance.stop()


def wait_for_state(api: Api, job_id: str, state: str) -> Any:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        status, body, _ = api.call("GET", f"/api/v1/jobs/{job_id}/")
        assert status == 200
        if body["state"] == state:
            return body
        assert body["state"] in {"queued", "running"}, body
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_backup_is_accepted_runs_and_produces_a_real_copy(server: tuple[LocalServer, Api, Path]) -> None:
    _, api, data = server
    status, body, _ = api.call("POST", "/api/v1/system/backup/", **{"Idempotency-Key": "backup-key-1"})
    assert status == 202 and set(body) == {"job_id"} and re.fullmatch(r"[0-9a-f]{32}", body["job_id"])
    again = api.call("POST", "/api/v1/system/backup/", **{"Idempotency-Key": "backup-key-1"})
    assert again[1] == body
    job = wait_for_state(api, body["job_id"], "succeeded")
    assert job["progress"] == 100
    assert set(job) == {
        "id", "kind", "state", "cancel_requested", "progress", "error_code", "notice", "created_at", "started_at",
        "finished_at", "measures",
    }
    # Counts and sizes of PDF tasks only: a backup reports none.
    assert job["measures"] == {}
    copies = list((data / "backups").glob("app-*.sqlite3"))
    assert len(copies) == 1
    reader = sqlite3.connect(copies[0])
    assert reader.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    reader.close()
    status, listing, headers = api.call("GET", "/api/v1/jobs/")
    assert status == 200 and [row["id"] for row in listing] == [body["job_id"]]
    assert str(data) not in json.dumps(listing) and "db;dur=" in headers["Server-Timing"]


def test_unknown_ids_bad_keys_and_authentication(server: tuple[LocalServer, Api, Path]) -> None:
    _, api, _ = server
    for path in ("/api/v1/jobs/" + "0" * 32 + "/", "/api/v1/jobs/not-an-id/", "/api/v1/jobs/..%2f..%2f/"):
        assert api.call("GET", path)[0] == 404
    assert api.call("POST", "/api/v1/jobs/" + "0" * 32 + "/cancel/")[0] == 404
    assert api.call("POST", "/api/v1/system/backup/", **{"Idempotency-Key": "bad key!"})[0] == 400
    for method, path in (("GET", "/api/v1/jobs/"), ("POST", "/api/v1/system/backup/")):
        assert api.call(method, path, token="wrong")[0] == 401  # noqa: S106 - deliberately invalid
    assert api.call("POST", "/api/v1/system/backup/", Origin="http://evil.test")[0] == 403
    assert Job.objects.count() == 0


def test_a_full_queue_answers_429(server: tuple[LocalServer, Api, Path]) -> None:
    instance, api, _ = server
    assert instance.storage is not None and instance.storage.manager is not None
    instance.storage.manager.max_queued = 0
    status, body, headers = api.call("POST", "/api/v1/system/backup/")
    assert (status, body["code"], headers["Retry-After"]) == (429, "too_many_requests", "5")


def test_job_routes_report_unavailable_without_the_service(session: runtime.Session) -> None:
    meta: dict[str, Any] = {"HTTP_HOST": session.authority, "HTTP_AUTHORIZATION": f"Bearer {session.token}"}
    assert Client().get("/api/v1/jobs/", **meta).status_code == 503
    assert Client().get("/api/v1/jobs/" + "0" * 32 + "/", **meta).status_code == 503


def test_private_storage_layout_and_single_instance(server: tuple[LocalServer, Api, Path]) -> None:
    instance, _, data = server
    for name in ("db", "tmp", "backups", "logs"):
        assert (data / name).is_dir(), name
    assert Path(tempfile.gettempdir()) == data / "tmp"
    # A second process would be refused by the lock file; this exercises the same lock.
    from ioai_launcher.storage import InstanceRunning, Storage

    second = Storage(data)
    with pytest.raises(InstanceRunning):
        second.open()
    assert second.close()
    assert instance.session is not None


def test_a_damaged_database_stops_startup_with_a_fixed_code(tmp_path: Path) -> None:
    data = tmp_path / "data"
    (data / "db").mkdir(parents=True)
    (data / "db/app.sqlite3").write_bytes(b"garbage" * 1000)
    previous = tempfile.gettempdir()
    server = LocalServer(data)
    with pytest.raises(StartupError) as error:
        server.start()
    assert error.value.code in {"database_unavailable", "database_damaged"}
    assert (data / "db/app.sqlite3").read_bytes() == b"garbage" * 1000
    assert tempfile.gettempdir() == previous and runtime.current() is None
    # The lock was released, so a later start is possible.
    (data / "db/app.sqlite3").unlink()
    healthy = LocalServer(data)
    healthy.start()
    assert healthy.stop()
