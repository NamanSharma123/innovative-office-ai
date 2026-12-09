"""TEST-RES-01..: the shared memory budget and the assistant's mode choice."""

import pytest

from core import memory_budget as budget
from engine import assistant, assistant_modes

GB = 1024 * budget.MB


def _now(available: int, total: int = 8 * GB, commit: int | None = 20 * GB) -> budget.Snapshot:
    return budget.Snapshot(total, available, commit, 0.0)


def test_the_reserve_is_never_below_the_floor_and_grows_with_memory() -> None:
    """TEST-RES-01"""
    assert budget.reserve(4 * GB) == budget.MIN_RESERVE_BYTES
    assert budget.reserve(64 * GB) > budget.MIN_RESERVE_BYTES


def test_work_fits_only_if_the_reserve_is_left_in_physical_and_committed_memory() -> None:
    """TEST-RES-02"""
    need = 1 * GB
    assert budget.fits(need, _now(2 * GB))
    assert not budget.fits(need, _now(need + budget.MIN_RESERVE_BYTES - 1))
    assert not budget.fits(need, _now(4 * GB, commit=need))  # plenty of RAM, no commit headroom
    assert budget.fits(need, _now(2 * GB, commit=None))  # unreadable commit is not a refusal


def test_the_best_mode_that_fits_is_chosen_and_a_named_mode_is_a_ceiling() -> None:
    """TEST-RES-03"""
    assert assistant_modes.choose("auto", _now(6 * GB)).name == "performance"
    assert assistant_modes.choose("lite", _now(6 * GB)).name == "lite"
    tight = _now(assistant_modes.MODES["balanced"].need_bytes + budget.MIN_RESERVE_BYTES + 1)
    assert assistant_modes.choose("auto", tight).name == "balanced"
    assert assistant_modes.choose("performance", tight).name == "balanced"
    low = _now(assistant_modes.MODES["lite"].need_bytes + budget.MIN_RESERVE_BYTES + 1)
    assert assistant_modes.choose("auto", low).name == "lite"


def test_with_no_room_the_request_is_declined_with_the_figures() -> None:
    """TEST-RES-04: never a fake answer, never a silent attempt."""
    with pytest.raises(assistant_modes.NoRoom) as declined:
        assistant_modes.choose("auto", _now(600 * budget.MB))
    assert declined.value.available == 600 * budget.MB
    assert declined.value.need > assistant_modes.MODES["lite"].need_bytes


def test_every_mode_leaves_room_for_a_prompt_and_prompts_are_shortened_to_it() -> None:
    """TEST-RES-05"""
    for mode in assistant_modes.MODES.values():
        assert mode.prompt_tokens > 512 and mode.context >= mode.prompt_tokens + mode.new_tokens
        prompt, truncated = assistant.build_prompt("summarize", "en", "Summarize.", "word " * 30_000,
                                                   prompt_tokens=mode.prompt_tokens)
        assert truncated and assistant.estimate_tokens(prompt) <= mode.prompt_tokens + 100
    sizes = [assistant_modes.MODES[name].need_bytes for name in assistant_modes.LADDER]
    assert sizes == sorted(sizes, reverse=True)
