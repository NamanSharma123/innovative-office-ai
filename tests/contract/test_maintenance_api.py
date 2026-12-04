"""Settings and storage API over a real socket against the real service (TEST-SET-03)."""

import http.client
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core import runtime
from ioai_launcher.server import LocalServer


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
    assert call(session, "GET", "/api/v1/settings/") == (200, {"theme": "system", "retention_hours": 24,
                                                              "low_disk_gb": 2})
    chosen = {"theme": "dark", "retention_hours": 72, "low_disk_gb": 3}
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
