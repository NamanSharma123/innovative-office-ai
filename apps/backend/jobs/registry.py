"""Job kinds. Only registered kinds run; a client never names a module, function, path or command."""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class JobStopped(Exception):
    """Raised inside a thread job when it must stop."""


class JobFailed(Exception):
    """A failure with a fixed, safe code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class JobContext:
    """Cooperative control for thread jobs (I/O work)."""

    job_id: str
    params: dict[str, Any]
    stop: threading.Event
    deadline_passed: Callable[[], bool]
    report: Callable[[int], None]

    def check(self) -> None:
        if self.stop.is_set() or self.deadline_passed():
            raise JobStopped

    def progress(self, percent: int) -> None:
        self.check()
        self.report(max(0, min(99, int(percent))))


@dataclass(frozen=True)
class JobKind:
    """A thread kind has a `handler`. A process kind (CPU-heavy or native work) has a `target`.

    A thread job that never calls `check` cannot be interrupted, so untrusted parsing and native code
    must use a process kind, which can always be killed.
    """

    name: str
    timeout_seconds: float
    handler: Callable[[JobContext], dict[str, Any]] | None = None
    target: str | None = None
    memory_limit_bytes: int = 512 * 1024 * 1024
    process_limit: int = 8
    # Extra import roots for the worker; trusted application values only.
    python_paths: tuple[Path, ...] = ()
    # False: a job still queued when the application closed is not started at the next launch.
    resumable: bool = True

    def __post_init__(self) -> None:
        if (self.handler is None) == (self.target is None):
            raise ValueError("a job kind needs exactly one of handler or target")

    @property
    def uses_process(self) -> bool:
        return self.target is not None
