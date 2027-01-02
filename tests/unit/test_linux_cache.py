"""Temporary files of the Ubuntu window lie in the person's own cache folder (XDG_CACHE_HOME) and go with it."""

import sys
import tempfile
from pathlib import Path

import pytest

from ioai_launcher import linux_window


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="NOT RUN: Linux only")
def test_temporary_files_lie_in_the_cache_folder_and_go(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    folder = linux_window.own_temporary_folder()
    try:
        assert folder.parent == tmp_path / "cache/innovative-office-ai/tmp"
        assert tempfile.gettempdir() == str(folder)
        assert folder.stat().st_mode & 0o077 == 0
    finally:
        linux_window.give_back(folder)
    assert not folder.exists() and tempfile.gettempdir() != str(folder)
