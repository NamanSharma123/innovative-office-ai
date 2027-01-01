"""Which model answers (TEST-ROUTE): the task, what is installed and the memory free now decide; nothing is forced."""

import hashlib
import os
from pathlib import Path

import pytest

from core import memory_budget as budget
from engine import assistant, assistant_models, assistant_router
from engine.assistant_models import LITE, STANDARD

GB = 1024 * budget.MB
READY = {"standard": "ready", "lite": "ready"}


def _now(available: int, total: int = 16 * GB) -> budget.Snapshot:
    return budget.Snapshot(total, available, None, 0.0)


def test_lite_is_limited_to_reading_tasks_and_standard_does_everything() -> None:
    """TEST-ROUTE-01: the pinned specs; Lite may only summarise and answer questions about a document."""
    assert LITE.tasks == {"summarize", "ask"}
    assert STANDARD.tasks == set(assistant.TASKS)
    assert LITE.sha256 == "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517"
    assert LITE.file != STANDARD.file and LITE.folder(Path("models/assistant")) == Path("models/assistant-lite")
    assert set(LITE.files) == {LITE.file, *assistant.RUNTIME_FILES} and len(LITE.files) == len(STANDARD.files)
    assert LITE.need_bytes < STANDARD.need_bytes < 2_100 * budget.MB


def test_auto_prefers_standard_when_it_fits() -> None:
    """TEST-ROUTE-02"""
    chosen = assistant_router.route("summarize", "auto", "auto", READY, _now(8 * GB))
    assert chosen.model is STANDARD and not chosen.substituted and chosen.reason == "best_fit"


def test_a_weaker_model_answers_only_openly_and_only_when_it_can_do_the_task() -> None:
    """TEST-ROUTE-03: Standard does not fit, Lite does: Lite answers and the route says it was a substitution."""
    room = STANDARD.need_bytes - 1 + budget.reserve(16 * GB)
    chosen = assistant_router.route("ask", "auto", "auto", READY, _now(room))
    assert chosen.model is LITE and chosen.substituted and chosen.reason == "low_memory"
    # Drafting is not something Lite can do, so nothing is substituted: the request is declined.
    with pytest.raises(assistant_router.Refused) as declined:
        assistant_router.route("write", "auto", "auto", READY, _now(room))
    assert declined.value.code == "out_of_memory" and declined.value.need >= STANDARD.need_bytes


def test_a_model_asked_for_by_name_is_never_swapped() -> None:
    """TEST-ROUTE-04"""
    room = STANDARD.need_bytes - 1 + budget.reserve(16 * GB)
    with pytest.raises(assistant_router.Refused) as declined:
        assistant_router.route("summarize", "standard", "auto", READY, _now(room))
    assert declined.value.code == "out_of_memory"
    chosen = assistant_router.route("summarize", "lite", "auto", READY, _now(room))
    assert chosen.model is LITE and chosen.reason == "asked_for" and not chosen.substituted
    with pytest.raises(assistant_router.Refused) as unsupported:
        assistant_router.route("write", "lite", "auto", READY, _now(8 * GB))
    assert unsupported.value.code == "model_task_unsupported"
    with pytest.raises(assistant_router.Refused) as unknown:
        assistant_router.route("ask", "gpt", "auto", READY, _now(8 * GB))
    assert unknown.value.code == "unknown_model"


def test_only_lite_installed_reads_documents_and_declines_the_rest_with_a_reason() -> None:
    """TEST-ROUTE-05"""
    only_lite = {"standard": "missing", "lite": "ready"}
    chosen = assistant_router.route("summarize", "auto", "auto", only_lite, _now(8 * GB))
    assert chosen.model is LITE and chosen.reason == "only_installed" and not chosen.substituted
    with pytest.raises(assistant_router.Refused) as refused:
        assistant_router.route("improve", "auto", "auto", only_lite, _now(8 * GB))
    assert refused.value.code == "model_missing"
    with pytest.raises(assistant_router.Refused) as changed:
        assistant_router.route("improve", "auto", "auto", {"standard": "changed", "lite": "ready"}, _now(8 * GB))
    assert changed.value.code == "model_changed"


def test_lite_gets_the_smaller_modes_and_a_measured_budget() -> None:
    """TEST-ROUTE-06: Lite's largest context was never measured, so it is not offered; the budget is Lite's own."""
    assert assistant_router.route("ask", "lite", "auto", READY, _now(8 * GB)).mode.name == "balanced"
    assert assistant_router.route("ask", "lite", "performance", READY, _now(8 * GB)).mode.name == "balanced"
    tight = _now(LITE.need_bytes + budget.reserve(16 * GB) + 1)
    assert assistant_router.route("ask", "lite", "auto", READY, tight).mode.name == "compact"
    # Commit headroom counts too: plenty of free RAM with no commit left declines the request.
    starved = budget.Snapshot(16 * GB, 8 * GB, 100 * budget.MB, 0.0)
    with pytest.raises(assistant_router.Refused):
        assistant_router.route("ask", "lite", "auto", READY, starved)


def test_a_folder_is_ready_only_when_every_pinned_file_matches(tmp_path: Path) -> None:
    """TEST-ROUTE-07: integrity of a model folder, with files of this test's own (the pins are a parameter)."""
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "a.dll").write_bytes(b"runtime")
    (tmp_path / "m.gguf").write_bytes(b"model")
    pins = {
        "m.gguf": hashlib.sha256(b"model").hexdigest(), "runtime/a.dll": hashlib.sha256(b"runtime").hexdigest(),
    }
    assert assistant.installed(tmp_path, pins) == "ready"
    (runtime / "extra.dll").write_bytes(b"planted")
    assert assistant.installed(tmp_path, pins) == "changed"
    (runtime / "extra.dll").unlink()
    assert assistant.installed(tmp_path, pins) == "ready"
    (tmp_path / "m.gguf").write_bytes(b"MODEL")
    # A same-size change within one tick of the file system's clock would leave the time as it was.
    os.utime(tmp_path / "m.gguf", (1, 1))
    assert assistant.installed(tmp_path, pins) == "changed"
    assert assistant.installed(tmp_path / "none", pins) == "missing"
    # The same folder judged against the other model's pins is not ready.
    assert assistant.installed(tmp_path, assistant_models.LITE.files) != "ready"
