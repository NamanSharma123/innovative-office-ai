"""TEST-EMB-73: how long an editor launch waits for LibreOffice's first process before it counts as ready.

Measured on the installed engine (docs/progress.md, 2026-12-22 (6)): a profile copied from the engine template never
restarts, and waiting the full 8 s made every start 8.1 s instead of 2.1 s. The logic is tested here without an editor;
the real timing is measured against the real engine by `scripts/qa/embedded_startup_timings.py`.
"""

import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from engine.embed import agent as module
from engine.embed.agent import AgentError, EditorAgent


def make(settle: float, generation: int) -> Any:
    instance = EditorAgent.__new__(EditorAgent)
    instance._settle_seconds = settle
    instance._generation = generation
    instance._attached_at = time.monotonic()
    instance._connected = threading.Event()
    instance._connected.set()
    instance._lock = threading.Lock()
    instance.pipe_lock = SimpleNamespace(failed=False, locked=threading.Event(), active=False, pid=0)
    instance.pipe_lock.locked.set()
    instance.call = lambda *args, **kwargs: True  # type: ignore[method-assign]
    return instance


def test_a_template_profile_waits_less_than_one_built_from_nothing() -> None:
    assert module.settle_seconds_for(False) == module.FIRST_PROCESS_SETTLE_SECONDS
    assert module.settle_seconds_for(True) == module.SEEDED_SETTLE_SECONDS
    assert 1.0 <= module.SEEDED_SETTLE_SECONDS < module.FIRST_PROCESS_SETTLE_SECONDS  # shorter, never none


def test_the_agent_keeps_its_wait_and_defaults_to_the_long_one() -> None:
    assert make(2.0, 1)._settle_seconds == 2.0
    import inspect

    default = inspect.signature(EditorAgent.__init__).parameters["settle_seconds"].default
    assert default == module.FIRST_PROCESS_SETTLE_SECONDS


def test_the_first_process_must_stay_for_the_wait_before_it_is_ready() -> None:
    agent = make(30.0, 1)  # a long wait, so that it is not over within the short timeout below
    with pytest.raises(AgentError):
        agent.wait_ready(lambda: True, timeout=0.4)


def test_a_short_wait_is_enough_when_the_first_process_has_stayed() -> None:
    agent = make(0.2, 1)
    agent._check_isolation = lambda: None
    began = time.monotonic()
    agent.wait_ready(lambda: True, timeout=5.0)
    assert 0.15 <= time.monotonic() - began < 3.0


def test_a_restart_of_the_first_process_makes_the_launch_ready_at_once() -> None:
    agent = make(30.0, 2)  # second process: no wait at all
    agent._check_isolation = lambda: None
    began = time.monotonic()
    agent.wait_ready(lambda: True, timeout=5.0)
    assert time.monotonic() - began < 1.0
