"""Reading the browser's files before they are needed. Nothing may depend on it."""

import sys
from pathlib import Path

import pytest

from ioai_launcher import ahead


def test_files_are_read_whole_and_missing_ones_left_out(tmp_path: Path) -> None:
    (tmp_path / "msedge.dll").write_bytes(b"x" * (ahead.PIECE + 7))
    (tmp_path / "Locales").mkdir()
    (tmp_path / "Locales" / "en-US.pak").write_bytes(b"abc")
    assert ahead.read(tmp_path) == ahead.PIECE + 10
    assert ahead.read(tmp_path / "gone") == 0


def test_a_failure_stays_in_the_log(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ahead, "runtime", lambda: 1 / 0)
    ahead._work()
    assert ahead.done is None


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")
def test_the_installed_runtime_is_found() -> None:
    folder = ahead.runtime()
    assert folder is not None and (folder / "msedge.dll").is_file()
