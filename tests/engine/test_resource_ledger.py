"""TEST-RES-01..: one shared account of memory promised to work that has just started (core.memory_budget.Ledger)."""

from pathlib import Path

import pytest

from core import memory_budget
from core.memory_budget import MB, Ledger, Snapshot


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def room(available_mb: int, total_mb: int = 8192) -> Snapshot:
    return Snapshot(total=total_mb * MB, available=available_mb * MB, commit_headroom=None, cpu_percent=0.0)


def test_a_start_that_has_not_settled_counts_against_the_next_one():
    """TEST-RES-01: two starts admitted a moment apart must not both see the same free memory."""
    ledger = Ledger(Clock())
    now = room(1500)  # 1500 free, 512 reserve: 988 MB usable
    assert ledger.room_for(450 * MB, now)
    ledger.promise("editor:a", 450 * MB)
    assert ledger.room_for(450 * MB, now)  # 900 of 988
    ledger.promise("editor:b", 450 * MB)
    assert not ledger.room_for(450 * MB, now)  # a third would overshoot


def test_a_promise_ends_when_it_settles_or_is_released():
    """TEST-RES-02: once the work shows in the measured memory (or ends) it is no longer counted twice."""
    clock = Clock()
    ledger = Ledger(clock)
    ledger.promise("job:1", 500 * MB)
    assert ledger.pending() == 500 * MB
    clock.now += Ledger.SETTLE_SECONDS + 1
    assert ledger.pending() == 0
    ledger.promise("job:2", 300 * MB)
    ledger.release("job:2")
    assert ledger.pending() == 0


def test_background_work_leaves_an_editors_headroom_while_a_document_is_open():
    """TEST-RES-03: editing the open document has priority over background work."""
    ledger = Ledger(Clock())
    now = room(1500)  # 988 MB usable
    need = 800 * MB
    assert ledger.room_for(need, now, background=True)  # no document open: it may use it
    ledger.documents_open = lambda: 1
    assert not ledger.room_for(need, now, background=True)  # 800 + 250 headroom > 988
    assert ledger.room_for(need, now)  # an editor is not held back by that rule


def test_the_shared_ledger_is_the_one_the_jobs_and_the_editors_use():
    """TEST-RES-04: there is one ledger; its rule is the same `fits` that the rest of the product patches and reads."""
    assert isinstance(memory_budget.ledger, Ledger)
    assert memory_budget.ledger.room_for(0, room(4000))
    assert not memory_budget.ledger.room_for(10_000 * MB, room(4000))


def test_an_editor_that_is_ready_no_longer_counts_as_promised(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-RES-05: once an editor is ready its memory is in the measured free memory; counting it twice refused
    the next document in the installed application (a third document was refused with 850 MB free)."""
    from test_autosave import rig, start

    editors, made, _ = rig(monkeypatch, tmp_path)
    first = start(editors, made, "writer", False)  # waits until it is ready
    assert memory_budget.ledger.pending() == 0, first


def test_a_document_that_does_not_fit_is_admitted_after_open_documents_give_memory_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-RES-06: before refusing, the memory held by the documents already open is given back and asked again."""
    from test_autosave import rig, start
    from test_embed_multidoc import REGION

    editors, made, _ = rig(monkeypatch, tmp_path)
    editors.MAKE_ROOM_SECONDS = 1.0
    start(editors, made, "writer", False)
    made[0]._editor_pid = lambda: 4321  # type: ignore[method-assign]
    given_back: list[int] = []
    tight = [True]
    monkeypatch.setattr(editors, "_trimmer", lambda pid: given_back.append(pid) or tight.__setitem__(0, False) or 1)
    monkeypatch.setattr(memory_budget, "fits", lambda need, now: not tight[0])
    second = editors.start("sheets", REGION)
    assert given_back == [4321]  # the open document gave memory back, then the new one fitted
    assert second in editors._slots


def test_a_document_that_still_does_not_fit_after_giving_memory_back_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-RES-07: the usual refusal, nothing is closed."""
    from test_autosave import rig, start
    from test_embed_multidoc import REGION

    from engine.embed import manager as module

    editors, made, _ = rig(monkeypatch, tmp_path)
    editors.MAKE_ROOM_SECONDS = 0.5
    start(editors, made, "writer", False)
    made[0]._editor_pid = lambda: 4321  # type: ignore[method-assign]
    monkeypatch.setattr(editors, "_trimmer", lambda pid: 1)
    monkeypatch.setattr(memory_budget, "fits", lambda need, now: False)
    with pytest.raises(module.EditorRefused) as refused:
        editors.start("sheets", REGION)
    assert refused.value.code == "not_enough_memory"
    assert len(editors._slots) == 1
