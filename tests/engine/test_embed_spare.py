"""TEST-EMB-40..43: when a spare editor may exist (B21). Fake sessions: no LibreOffice is started here."""

import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from core import memory_budget
from engine.embed import manager as module


class FakeSession:
    def __init__(self) -> None:
        self.prepared = threading.Event()
        self.closed = threading.Event()

    def prepare(self) -> None:
        self.prepared.set()

    def alive(self) -> bool:
        return not self.closed.is_set()

    def close(self) -> None:
        self.closed.set()


def make(monkeypatch: pytest.MonkeyPatch, *, protected: bool = True, fits: Any = lambda need, now: True) -> Any:
    service = SimpleNamespace(
        engine=SimpleNamespace(state="available"), network_protection=lambda: SimpleNamespace(protected=protected),
    )
    monkeypatch.setattr(memory_budget, "fits", fits)
    editors = module.EmbeddedEditors(service, lambda: None)  # type: ignore[arg-type]
    made: list[FakeSession] = []

    def new() -> FakeSession:
        made.append(FakeSession())
        return made[-1]

    monkeypatch.setattr(editors, "_new_session", new)
    return editors, made


def test_no_spare_without_verified_network_protection(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-40"""
    editors, made = make(monkeypatch, protected=False)
    editors.warm()
    assert made == []


def test_no_spare_when_memory_is_short(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-41"""
    editors, made = make(monkeypatch, fits=lambda need, now: False)
    editors.warm()
    assert made == []


def test_only_one_spare_and_shutdown_ends_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-42"""
    editors, made = make(monkeypatch)
    editors.warm()
    editors.warm()
    assert len(made) == 1 and made[0].prepared.wait(5)
    editors.shutdown()
    assert made[0].closed.is_set()
    editors.warm()
    assert len(made) == 1


def test_an_idle_spare_is_ended(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-43"""
    monkeypatch.setattr(module, "SPARE_IDLE_SECONDS", 0.05)
    monkeypatch.setattr(module, "SPARE_CHECK_SECONDS", 0.02)
    editors, made = make(monkeypatch)
    editors.warm()
    assert made[0].closed.wait(5)
    deadline = time.monotonic() + 5
    while editors._spare is not None and time.monotonic() < deadline:  # noqa: SLF001
        time.sleep(0.01)
    assert editors._spare is None  # noqa: SLF001
