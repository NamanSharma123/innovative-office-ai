"""A document whose engine ends before the first picture is started once more, and never more often."""

import logging
from typing import Any

import pytest

from engine import mac_live


class Process:
    def poll(self) -> int:
        return 4


class Session:
    made: list[Session] = []
    failures: list[Exception] = []

    def __init__(self, *_: Any) -> None:
        self.proc, self.closed = Process(), False
        self.made.append(self)

    def send(self, _: str) -> dict[str, Any]:
        if self.failures:
            raise self.failures.pop(0)
        return {"result": "ok"}

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def sessions(monkeypatch: pytest.MonkeyPatch) -> None:
    Session.made, Session.failures = [], []
    monkeypatch.setattr(mac_live, "Session", Session)


def test_a_second_start_replaces_the_first(caplog: pytest.LogCaptureFixture) -> None:
    Session.failures = [OSError("gone")]
    with caplog.at_level(logging.WARNING, "ioai.engine"):
        session, reply = mac_live.begin("sheets", "a")
    assert reply == {"result": "ok"}
    assert [item.closed for item in Session.made] == [True, False]
    assert session is Session.made[1]
    assert [record.message for record in caplog.records] == ["editor_start_failed"]


def test_it_is_not_tried_a_third_time() -> None:
    Session.failures = [OSError("gone"), OSError("gone"), OSError("gone")]
    with pytest.raises(OSError, match="gone"):
        mac_live.begin("sheets", "a")
    assert [item.closed for item in Session.made] == [True, True]


def test_a_refused_document_is_not_tried_again() -> None:
    Session.failures = [ValueError("refused")]
    with pytest.raises(ValueError, match="refused"):
        mac_live.begin("writer", "a")
    assert [item.closed for item in Session.made] == [True]
