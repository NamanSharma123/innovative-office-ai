"""Settings and storage API over a real socket against the real service (TEST-SET-03)."""

import http.client
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core import runtime
from ioai_launcher.server import LocalServer
from jobs.recent import record_opened


def call(session: runtime.Session, method: str, path: str, body: Any = None) -> tuple[int, Any]:
    connection = http.client.HTTPConnection("127.0.0.1", session.port, timeout=30)
    headers = {"Authorization": f"Bearer {session.token}"}
    if method == "POST":
        headers |= {"Origin": session.origin, "Content-Type": "application/json"}
    connection.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
    response = connection.getresponse()
    result = json.loads(response.read())
    connection.close()
    return response.status, result


@pytest.fixture
def running(tmp_path: Path) -> Iterator[tuple[runtime.Session, Path]]:
    data = tmp_path / "data"
    server = LocalServer(data)
    session = server.start()
    yield session, data
    assert server.stop()


def test_settings_and_storage_requests(running: tuple[runtime.Session, Path]) -> None:
    """TEST-SET-03"""
    session, data = running
    assert call(session, "GET", "/api/v1/settings/") == (200, {"theme": "light", "retention_hours": 24,
                                                              "low_disk_gb": 2, "autosave_minutes": 5})
    chosen = {"theme": "dark", "retention_hours": 72, "low_disk_gb": 3, "autosave_minutes": 5}
    # A request without the autosave field keeps the current value; it never silently resets it.
    assert call(session, "POST", "/api/v1/settings/", {"theme": "dark", "retention_hours": 72, "low_disk_gb": 3}) == (
        200, chosen)
    assert call(session, "POST", "/api/v1/settings/", {**chosen, "autosave_minutes": 0})[1]["autosave_minutes"] == 0
    assert call(session, "POST", "/api/v1/settings/", {**chosen, "autosave_minutes": 61})[0] == 400
    assert call(session, "POST", "/api/v1/settings/", {**chosen, "autosave_minutes": True})[0] == 400
    assert call(session, "GET", "/api/v1/settings/")[1]["autosave_minutes"] == 0
    assert call(session, "POST", "/api/v1/settings/", chosen) == (200, chosen)
    assert call(session, "GET", "/api/v1/settings/")[1] == chosen
    assert call(session, "POST", "/api/v1/settings/", {**chosen, "retention_hours": 0})[0] == 400
    assert call(session, "GET", "/api/v1/settings/")[1] == chosen

    status, report = call(session, "GET", "/api/v1/system/storage/")
    assert status == 200 and {item["id"] for item in report["categories"]} >= {"temporary", "database", "recovery"}
    assert str(data) not in json.dumps(report)
    assert call(session, "POST", "/api/v1/system/storage/clean/", {})[0] == 400
    assert call(session, "POST", "/api/v1/system/storage/clean/", {"confirm": False})[0] == 400
    status, result = call(session, "POST", "/api/v1/system/storage/clean/", {"confirm": True})
    assert status == 200 and result["freed_bytes"] >= 0


def test_recent_entries_are_removed_without_touching_files(
    running: tuple[runtime.Session, Path], tmp_path: Path
) -> None:
    """TEST-REC-10"""
    session, _ = running
    first, second = tmp_path / "one.docx", tmp_path / "two.docx"
    for path in (first, second):
        path.write_bytes(b"kept")
        record_opened(path)
    entries = call(session, "GET", "/api/v1/documents/recent/")[1]
    assert [item["name"] for item in entries] == ["two.docx", "one.docx"]
    forget = "/api/v1/documents/recent/forget/"
    assert call(session, "POST", forget, {})[0] == 400
    assert call(session, "POST", forget, {"recent_id": entries[0]["id"]}) == (200, {"removed": 1})
    assert [item["name"] for item in call(session, "GET", "/api/v1/documents/recent/")[1]] == ["one.docx"]
    assert call(session, "POST", forget, {"confirm": True}) == (200, {"removed": 1})
    assert call(session, "GET", "/api/v1/documents/recent/")[1] == []
    assert first.read_bytes() == b"kept" and second.read_bytes() == b"kept"


def test_pin_survives_recent_limit_and_forget_removes_it(running: tuple[runtime.Session, Path]) -> None:
    session, data = running
    url = "/api/v1/documents/recent/"
    record_opened(data / "pinned.xlsx")
    entry = call(session, "GET", url)[1][0]
    payload = {"recent_id": entry["id"], "pinned": True}
    assert call(session, "POST", url+"pin/", payload) == (200, payload)
    for number in range(51):
        record_opened(data / f"{number}.docx")
    items = call(session, "GET", url)[1]
    assert len(items) == 50 and items[0] == {**entry, "pinned": True}
    assert call(session, "POST", url+"forget/", {"recent_id": entry["id"]}) == (200, {"removed": 1})
    assert call(session, "POST", url+"pin/", payload)[0] == 409
