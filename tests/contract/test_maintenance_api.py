"""Settings and storage API over a real socket against the real service (TEST-SET-03)."""

import http.client
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core import document_views, runtime
from ioai_launcher.server import LocalServer
from jobs.recent import file_facts, record_export, record_opened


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


RIBBON = {"ribbon_compact": False, "quick_access": ["save", "undo", "redo"], "ribbon_hidden": [],
          "favorite_actions": [], "favorite_templates": []}


def test_settings_and_storage_requests(running: tuple[runtime.Session, Path]) -> None:
    """TEST-SET-03"""
    session, data = running
    assert call(session, "GET", "/api/v1/settings/") == (200, {"theme": "light", "retention_hours": 24,
                                                              "low_disk_gb": 2, "autosave_minutes": 5,
                                                              "live_autosave_seconds": 15, "recovery_days": 0,
                                                              **RIBBON})
    chosen = {"theme": "dark", "retention_hours": 72, "low_disk_gb": 3, "autosave_minutes": 5,
              "live_autosave_seconds": 15, "recovery_days": 0, **RIBBON}
    # A request without the autosave field keeps the current value; it never silently resets it.
    assert call(session, "POST", "/api/v1/settings/", {"theme": "dark", "retention_hours": 72, "low_disk_gb": 3}) == (
        200, chosen)
    assert call(session, "POST", "/api/v1/settings/", {**chosen, "autosave_minutes": 0})[1]["autosave_minutes"] == 0
    assert call(session, "POST", "/api/v1/settings/", {**chosen, "autosave_minutes": 61})[0] == 400
    assert call(session, "POST", "/api/v1/settings/", {**chosen, "autosave_minutes": True})[0] == 400
    assert call(session, "GET", "/api/v1/settings/")[1]["autosave_minutes"] == 0
    assert call(session, "POST", "/api/v1/settings/", {**chosen, "live_autosave_seconds": 1})[0] == 400
    assert call(session, "POST", "/api/v1/settings/", {**chosen, "recovery_days": 366})[0] == 400
    limits = {"live_autosave_seconds": 60, "recovery_days": 30}
    assert call(session, "POST", "/api/v1/settings/", {**chosen, **limits}) == (200, {**chosen, **limits})
    assert call(session, "GET", "/api/v1/settings/")[1] == {**chosen, **limits}
    assert call(session, "POST", "/api/v1/settings/", chosen) == (200, chosen)
    assert call(session, "GET", "/api/v1/settings/")[1] == chosen
    # How the ribbon is arranged, and the favourites: short plain names in bounded lists, and nothing else.
    arranged = {**chosen, "ribbon_compact": True, "quick_access": ["print"], "ribbon_hidden": ["Slide Show"],
                "favorite_actions": ["pdf"], "favorite_templates": ["gst-calculator", "c" * 32]}
    assert call(session, "POST", "/api/v1/settings/", arranged) == (200, arranged)
    for wrong in ({"quick_access": ["save"] * 9}, {"favorite_templates": ["../x"]}, {"ribbon_hidden": ["<b>"]},
                  {"quick_access": "save"}, {"quick_access": [""]}, {"favorite_actions": ["x" * 41]},
                  {"ribbon_compact": "yes?"}):
        assert call(session, "POST", "/api/v1/settings/", {**arranged, **wrong})[0] == 400, wrong
    assert call(session, "GET", "/api/v1/settings/")[1] == arranged
    assert call(session, "POST", "/api/v1/settings/", chosen) == (200, chosen)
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
    unpinned = {**payload, "pinned": False}
    assert call(session, "POST", url+"pin/", unpinned) == (200, unpinned)
    assert not any(item.get("pinned") for item in call(session, "GET", url)[1])
    assert call(session, "POST", url+"pin/", payload) == (200, payload)
    assert call(session, "POST", url+"forget/", {"recent_id": entry["id"]}) == (200, {"removed": 1})
    assert call(session, "POST", url+"pin/", payload)[0] == 409


RECENT = "/api/v1/documents/recent/"


def test_recent_files_report_size_change_time_and_absence_but_never_a_path(
    running: tuple[runtime.Session, Path], tmp_path: Path
) -> None:
    session, _ = running
    folder = tmp_path / "private-folder-name"
    folder.mkdir()
    kept, gone = folder / "kept.docx", folder / "gone.docx"
    for path in (kept, gone):
        path.write_bytes(b"12345")
        record_opened(path.resolve())
    os.utime(kept, (1_700_000_000, 1_700_000_000))
    gone.unlink()
    items = {item["name"]: item for item in call(session, "GET", RECENT)[1]}
    assert items["kept.docx"]["size"] == 5 and items["kept.docx"]["modified_at"].startswith("2023-11-14T22:13:20")
    assert "missing" not in items["kept.docx"]
    assert items["gone.docx"]["missing"] is True and "size" not in items["gone.docx"]
    # The folder's own name is shown; nothing above it is.
    assert items["kept.docx"]["folder"] == "private-folder-name"
    text = json.dumps(items)
    assert str(folder) not in text and str(tmp_path) not in text and tmp_path.name not in text


def test_created_opened_and_favourite_are_kept_apart(running: tuple[runtime.Session, Path], tmp_path: Path) -> None:
    session, _ = running
    made, used = tmp_path.resolve() / "made.docx", tmp_path.resolve() / "used.xlsx"
    record_export(made)
    record_opened(used)
    items = {item["name"]: item for item in call(session, "GET", RECENT)[1]}
    assert "created_at" in items["made.docx"] and "last_opened_at" not in items["made.docx"]
    assert "last_opened_at" in items["used.xlsx"] and "created_at" not in items["used.xlsx"]
    record_opened(made)
    again = {item["name"]: item for item in call(session, "GET", RECENT)[1]}["made.docx"]
    assert again["created_at"] == items["made.docx"]["created_at"] and "last_opened_at" in again

    url = RECENT + "favorite/"
    choice = {"recent_id": items["used.xlsx"]["id"], "favorite": True}
    assert call(session, "POST", url, choice) == (200, choice)
    for number in range(51):
        record_opened(tmp_path / f"{number}.docx")
    listed = call(session, "GET", RECENT)[1]
    assert [item["name"] for item in listed if item.get("favorite")] == ["used.xlsx"]     # kept beyond the limit
    for number, item in enumerate([item for item in listed if not item.get("favorite")][:20]):
        status = call(session, "POST", url, {"recent_id": item["id"], "favorite": True})[0]
        assert status == (200 if number < 19 else 409)
    assert call(session, "POST", url, {**choice, "favorite": False})[0] == 200
    for body in ({}, {"recent_id": 1}, {**choice, "path": "/etc/passwd"}):
        assert call(session, "POST", url, body)[0] == 400


def test_duplicate_copies_the_bytes_and_never_replaces(running: tuple[runtime.Session, Path], tmp_path: Path) -> None:
    session, _ = running
    url, root = RECENT + "duplicate/", tmp_path.resolve()
    source, copy = root / "plan.docx", root / "plan copy.docx"
    source.write_bytes(b"exact bytes")
    record_opened(source)
    entry = {"recent_id": call(session, "GET", RECENT)[1][0]["id"]}
    choice: list[str | None] = [None]
    asked: list[str] = []
    document_views.set_save_picker(lambda suffix: asked.append(suffix) or choice[0])
    try:
        assert call(session, "POST", url, entry) == (200, {"saved": False, "name": None})
        choice[0] = str(copy)
        assert call(session, "POST", url, entry) == (200, {"saved": True, "name": "plan copy.docx"})
        assert copy.read_bytes() == source.read_bytes() == b"exact bytes" and asked == [".docx", ".docx"]
        assert "plan copy.docx" in [item["name"] for item in call(session, "GET", RECENT)[1]]
        for taken in (copy, source):
            choice[0] = str(taken)
            assert call(session, "POST", url, entry)[0] == 409
        for body, status in (({}, 400), ({"path": str(source)}, 400), ({"recent_id": 999}, 404)):
            assert call(session, "POST", url, body)[0] == status
        source.unlink()
        choice[0] = str(root / "third.docx")
        assert call(session, "POST", url, entry)[0] == 404 and not (root / "third.docx").exists()
    finally:
        document_views.set_save_picker(None)


@pytest.mark.skipif(sys.platform != "darwin" or os.getenv("IOAI_TEST_FINDER") != "1",
                    reason="NOT RUN: opens a real Finder window; set IOAI_TEST_FINDER=1")
def test_the_real_finder_shows_the_folder(running: tuple[runtime.Session, Path], tmp_path: Path) -> None:
    import time

    import Quartz

    def windows() -> set[int]:
        found = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListExcludeDesktopElements, 0)
        return {item["kCGWindowNumber"] for item in found
                if item.get("kCGWindowOwnerName") == "Finder" and item.get("kCGWindowLayer") == 0}

    session, _ = running
    listed = tmp_path.resolve() / "shown.docx"
    listed.write_bytes(b"x")
    record_opened(listed)
    entry = call(session, "GET", RECENT)[1][0]["id"]
    before = windows()
    assert call(session, "POST", RECENT + "reveal/", {"recent_id": entry}) == (200, {"shown": True})
    deadline = time.monotonic() + 15
    while not windows() - before and time.monotonic() < deadline:
        time.sleep(0.2)
    assert windows() - before, "Finder opened no window"


@pytest.mark.skipif(sys.platform == "win32", reason="NOT RUN: POSIX mount folders")
def test_listing_never_examines_attached_volumes(monkeypatch: pytest.MonkeyPatch) -> None:
    from jobs import recent
    from jobs.models import RecentFile

    def touched(_raw: str) -> Path:
        raise AssertionError("the volume was examined")

    monkeypatch.setattr(recent, "validate_document_path", touched)
    assert file_facts(RecentFile(path="/Volumes/share/a.docx")) == {}


def test_locate_accepts_only_the_picked_file_of_the_same_type(
    running: tuple[runtime.Session, Path], tmp_path: Path
) -> None:
    session, _ = running
    url, root = RECENT + "locate/", tmp_path.resolve()
    record_opened(root / "old.docx")
    entry = call(session, "GET", RECENT)[1][0]["id"]
    moved, other = root / "new.docx", root / "new.xlsx"
    moved.write_bytes(b"x")
    other.write_bytes(b"x")
    choice: list[str | None] = [None]
    document_views.set_file_picker(lambda: choice[0])
    try:
        assert call(session, "POST", url, {"recent_id": entry}) == (200, {"located": False})
        for bad in (str(other), str(root / "absent.docx"), "relative.docx", "//server/share/a.docx"):
            choice[0] = bad
            assert call(session, "POST", url, {"recent_id": entry})[0] == 400
        assert call(session, "GET", RECENT)[1][0]["name"] == "old.docx"
        choice[0] = str(moved)
        assert call(session, "POST", url, {"recent_id": entry}) == (200, {"located": True})
        item = call(session, "GET", RECENT)[1][0]
        assert item["name"] == "new.docx" and item["size"] == 1 and moved.read_bytes() == b"x"
        for body, status in (({}, 400), ({"path": str(moved)}, 400), ({"recent_id": 999}, 404)):
            assert call(session, "POST", url, body)[0] == status
    finally:
        document_views.set_file_picker(None)


@pytest.mark.skipif(sys.platform != "darwin", reason="NOT RUN: Finder is on macOS only")
def test_reveal_selects_a_listed_file_and_refuses_everything_else(
    running: tuple[runtime.Session, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, _ = running
    started: list[list[str]] = []
    monkeypatch.setattr("engine.views.subprocess.run",
                        lambda command, **_: started.append(command) or subprocess.CompletedProcess(command, 0))
    root, url = tmp_path.resolve(), RECENT + "reveal/"
    listed, link = root / "a; touch b.docx", root / "link.docx"
    listed.write_bytes(b"x")
    link.symlink_to(listed)
    for path in (listed, link, root / "gone.docx"):
        record_opened(path)
    ids = {item["name"]: item["id"] for item in call(session, "GET", RECENT)[1]}
    assert call(session, "POST", url, {"recent_id": ids[listed.name]}) == (200, {"shown": True})
    assert started == [["/usr/bin/open", "-R", str(listed)]]
    assert call(session, "POST", url, {"recent_id": ids["link.docx"]})[0] == 400
    assert call(session, "POST", url, {"recent_id": ids["gone.docx"]})[0] == 404
    assert call(session, "POST", url, {"path": str(listed)})[0] == 400
    assert len(started) == 1
