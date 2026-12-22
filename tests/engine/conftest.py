"""Engine test housekeeping.

Every EmbeddedEditors object starts one background autosave thread when it receives its first document. The
tests create many such objects and most never call shutdown(), so the threads would pile up for the rest of the
test run (and trip the thread-count check in test_translate). After each test the autosave loops of the objects
that test created are told to stop. This only stops the helper thread; it does not save, snapshot or close
anything.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def _stop_autosave_threads_after_each_test(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    try:
        from engine.embed import manager
    except Exception:  # the module is not importable in this environment: nothing to clean up
        yield
        return
    made: list[Any] = []
    original = manager.EmbeddedEditors.__init__

    def tracking(self: Any, *args: Any, **kwargs: Any) -> None:
        original(self, *args, **kwargs)
        made.append(self)

    monkeypatch.setattr(manager.EmbeddedEditors, "__init__", tracking)
    yield
    for editors in made:
        editors._autosave_stop.set()
        thread = editors._autosave_thread
        if thread is not None:
            thread.join(timeout=2)
