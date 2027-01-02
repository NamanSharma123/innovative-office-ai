"""The request to File Explorer is repeated once. Windows itself is replaced; tests/native asks the real one."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from engine import windows_shell


@contextmanager
def _nothing(_: int) -> Iterator[Any]:
    yield None


def test_it_asks_twice_and_answers_after_the_first(monkeypatch: pytest.MonkeyPatch) -> None:
    asked, second = [], threading.Event()

    def select(path: Path) -> None:
        asked.append(path)
        if len(asked) == 2:
            second.set()
            raise OSError("gone by now")

    monkeypatch.setattr(windows_shell, "_com", _nothing)
    monkeypatch.setattr(windows_shell, "_select", select)
    monkeypatch.setattr(windows_shell, "AGAIN_SECONDS", 0.3)
    windows_shell.show_in_folder(Path("a.docx"))
    assert len(asked) == 1
    assert second.wait(5) and asked == [Path("a.docx")] * 2


def test_a_refusal_is_reported_and_not_repeated(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    def refuse(path: Path) -> None:
        asked.append(path)
        raise OSError("the folder cannot be shown")

    monkeypatch.setattr(windows_shell, "_com", _nothing)
    monkeypatch.setattr(windows_shell, "_select", refuse)
    monkeypatch.setattr(windows_shell, "AGAIN_SECONDS", 0)
    with pytest.raises(OSError, match="cannot be shown"):
        windows_shell.show_in_folder(Path("a.docx"))
    assert len(asked) == 1
