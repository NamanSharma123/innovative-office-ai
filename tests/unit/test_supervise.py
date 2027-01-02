"""What a worker has said counts, however slowly this side reads it (found on hosted Windows, 2027-01-02)."""

import json
import queue
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from jobs import process_runner
from jobs.registry import JobFailed


def ended(code: int = 0) -> Any:
    return SimpleNamespace(poll=lambda: code, returncode=code)


def said(*messages: object, closed: bool = True) -> queue.Queue[bytes | None]:
    lines: queue.Queue[bytes | None] = queue.Queue()
    for message in messages:
        lines.put(json.dumps(message).encode() + b"\n")
    if closed:
        lines.put(None)
    return lines


def supervise(process: Any, lines: queue.Queue[bytes | None], pause: float = 0) -> dict[str, Any]:
    return process_runner._supervise(
        process, lines, threading.Event(), time.monotonic() + 20, lambda _value: time.sleep(pause))


def test_a_result_is_kept_when_progress_is_written_slowly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(process_runner, "EXIT_GRACE_SECONDS", 0.05)
    lines = said(*({"progress": number} for number in range(10)), {"result": {"pages": 50}})
    assert supervise(ended(), lines, pause=0.02) == {"pages": 50}


def test_an_ended_worker_whose_pipe_stays_open_is_not_waited_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(process_runner, "EXIT_GRACE_SECONDS", 0.05)
    begun = time.monotonic()
    with pytest.raises(JobFailed, match="worker_crashed"):
        supervise(ended(), said({"progress": 5}, closed=False))
    assert time.monotonic() - begun < 5


def test_a_result_from_a_worker_that_crashed_is_refused() -> None:
    with pytest.raises(JobFailed, match="worker_crashed"):
        supervise(ended(1), said({"result": {}}))
