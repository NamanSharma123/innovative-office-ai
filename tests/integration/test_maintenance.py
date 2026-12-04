"""Settings and storage management: the preview matches what is deleted, and protected data is never touched."""

import json
import os
import time
from pathlib import Path

import pytest

from core import app_settings
from core.private_dirs import ensure_private_directory
from engine import maintenance
from engine.workcopy import WorkCopies

OLD = time.time() - 10 * 86400


def put(path: Path, size: int, *, old: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if old:
        for item in (path, path.parent):
            os.utime(item, (OLD, OLD))
    return path


@pytest.fixture
def data(tmp_path: Path) -> Path:
    root = ensure_private_directory(tmp_path / "data")
    put(root / "tmp" / "job-old" / "a.bin", 100)
    put(root / "tmp" / "job-new" / "a.bin", 7, old=False)
    put(root / "db" / "app.sqlite3", 11)
    put(root / "backups" / "b.sqlite3", 13)
    put(root / "logs" / "app.log", 17)
    put(root / "editor-profiles-recoverable" / "set" / "unsaved.bin", 19)
    return root


def by_id(root: Path, copies: WorkCopies, active: bool = False) -> dict[str, maintenance.Category]:
    return {item.id: item for item in maintenance.usage(root, copies, 3600, active)}


def test_cleanup_removes_what_the_preview_said_and_nothing_protected(data: Path) -> None:
    """TEST-STO-13"""
    copies = WorkCopies(data / "workcopies")
    before = by_id(data, copies)
    assert before["temporary"].removable_bytes == 100 and before["temporary"].removable_items == 1
    assert before["temporary"].bytes == 107
    protected = ("database", "backups", "logs", "recovery")
    assert all(before[name].removable_items == 0 for name in protected)
    assert maintenance.clean(data, copies, 3600, False) == 100
    assert not (data / "tmp" / "job-old").exists() and (data / "tmp" / "job-new" / "a.bin").exists()
    after = by_id(data, copies)
    assert [after[name].bytes for name in protected] == [11, 13, 17, 19]


def test_temporary_files_are_left_while_a_job_is_running(data: Path) -> None:
    """TEST-STO-14"""
    copies = WorkCopies(data / "workcopies")
    assert by_id(data, copies, active=True)["temporary"].removable_items == 0
    assert maintenance.clean(data, copies, 3600, True) == 0
    assert (data / "tmp" / "job-old" / "a.bin").exists()


def test_a_link_in_the_temporary_folder_is_neither_followed_nor_removed(data: Path, tmp_path: Path) -> None:
    """TEST-STO-15"""
    outside = put(tmp_path / "outside" / "keep.txt", 5)
    link = data / "tmp" / "job-link"
    try:
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(outside.parent), str(link))
        else:
            link.symlink_to(outside.parent, target_is_directory=True)
    except OSError:
        pytest.skip("NOT RUN: a link could not be created")
    copies = WorkCopies(data / "workcopies")
    assert maintenance.clean(data, copies, 3600, False) == 100
    assert outside.read_bytes() == b"xxxxx"


@pytest.mark.parametrize("content", [
    b"", b"not json", b"[1]", b'{"theme": "pink", "retention_hours": 0, "low_disk_gb": true}', b"[" * 5000,
])
def test_damaged_or_unknown_settings_become_the_defaults(tmp_path: Path, content: bytes) -> None:
    """TEST-SET-01"""
    (tmp_path / app_settings.FILE_NAME).write_bytes(content)
    assert app_settings.load(tmp_path) == app_settings.AppSettings()


def test_settings_are_saved_and_read_back(tmp_path: Path) -> None:
    """TEST-SET-02"""
    chosen = app_settings.AppSettings(theme="dark", retention_hours=48, low_disk_gb=5)
    app_settings.save(tmp_path, chosen)
    assert app_settings.load(tmp_path) == chosen
    assert json.loads((tmp_path / app_settings.FILE_NAME).read_text(encoding="utf-8"))["theme"] == "dark"
    assert [p.name for p in tmp_path.iterdir()] == [app_settings.FILE_NAME]
