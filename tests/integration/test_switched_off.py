"""The application starts again after the computer was switched off with documents open."""

import sys
from pathlib import Path

import pytest

from core.private_dirs import PrivateDirectoryError, ensure_private_directory
from engine.detect import Engine
from ioai_launcher.storage import Storage


@pytest.mark.skipif(sys.platform == "win32", reason="NOT RUN: links and modes of Mac and Linux")
def test_it_starts_with_the_folders_of_open_documents_left_behind(tmp_path: Path) -> None:
    data = ensure_private_directory(tmp_path / "data")
    tmp = ensure_private_directory(data / "tmp")
    fonts = tmp / "live-office-k5wyklsp/job/fontconfig"
    fonts.mkdir(parents=True)
    fonts.chmod(0o755)
    outside = tmp_path / "mine.txt"
    outside.write_text("kept")
    (fonts / "cache-9").symlink_to(outside)
    recovery = ensure_private_directory(data / "live-recovery")
    (recovery / "writer.live").write_bytes(b"unsaved work")
    with pytest.raises(PrivateDirectoryError):  # what stopped it before
        ensure_private_directory(tmp, check_contents=True)
    storage = Storage(data, Engine("missing"))
    try:
        storage.open()
        assert not (tmp / "live-office-k5wyklsp").exists()
    finally:
        assert storage.close()
    assert outside.read_text() == "kept"
    assert (recovery / "writer.live").read_bytes() == b"unsaved work"


@pytest.mark.skipif(sys.platform == "win32", reason="NOT RUN: links and modes of Mac and Linux")
def test_anything_else_that_others_can_read_still_stops_it(tmp_path: Path) -> None:
    data = ensure_private_directory(tmp_path / "data")
    planted = ensure_private_directory(data / "tmp") / "other"
    planted.mkdir()
    planted.chmod(0o755)
    storage = Storage(data, Engine("missing"))
    try:
        with pytest.raises(PrivateDirectoryError):
            storage.open()
    finally:
        storage.close()
    assert planted.is_dir()
