"""Which Tesseract a Linux computer may use: the packaged copy, or the system's own that only root can change."""

import sys
from pathlib import Path

import pytest

from engine import macos_ocr

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="NOT RUN: POSIX file owners")


@posix_only
def test_a_library_this_user_could_change_is_not_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-LNX-10"""
    program = tmp_path / "5"
    (program / "tessdata").mkdir(parents=True)
    (program / "tessdata" / "eng.traineddata").write_bytes(b"x")
    planted = tmp_path / macos_ocr.LINUX_LIBRARY
    planted.write_bytes(b"x")
    assert not macos_ocr.only_root_can_change(planted)
    assert not macos_ocr.only_root_can_change(tmp_path / "missing")
    monkeypatch.setattr(macos_ocr, "LINUX_SYSTEM_LIBRARY", planted)
    monkeypatch.setattr(macos_ocr, "LINUX_SYSTEM_PROGRAM", program)
    assert macos_ocr.find_on_linux(None) is None


@posix_only
def test_a_link_to_a_file_of_this_user_is_judged_by_the_file(tmp_path: Path) -> None:
    """TEST-LNX-11: the folders and the target count, not the link."""
    assert macos_ocr.only_root_can_change(Path("/usr/bin/env"))
    (tmp_path / "mine").write_bytes(b"x")
    (tmp_path / "link").symlink_to(tmp_path / "mine")
    assert not macos_ocr.only_root_can_change(tmp_path / "link")


def test_a_packaged_copy_comes_first(tmp_path: Path) -> None:
    """TEST-LNX-12"""
    folder = tmp_path / "tesseract"
    folder.mkdir()
    (folder / macos_ocr.LINUX_LIBRARY).write_bytes(b"x")
    assert macos_ocr.find_on_linux(tmp_path) == folder


@pytest.mark.skipif(sys.platform != "linux", reason="NOT RUN: Linux only")
def test_the_library_is_looked_for_beside_its_data_or_in_the_system_folder(tmp_path: Path) -> None:
    """TEST-LNX-13"""
    assert macos_ocr.library(macos_ocr.LINUX_SYSTEM_PROGRAM) == macos_ocr.LINUX_SYSTEM_LIBRARY
    assert macos_ocr.library(tmp_path) == tmp_path / macos_ocr.LINUX_LIBRARY
