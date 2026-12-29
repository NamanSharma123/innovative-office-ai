"""TEST-TRIM-01..: documents out of view give their physical memory back; nothing is closed, saved or lost."""

import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psutil
import pytest
from test_autosave import rig, start

from core import process_memory


def tree_rss(pid: int) -> int:
    """The process and its children (a virtual-environment python starts the real one as a child)."""
    root = psutil.Process(pid)
    return sum(p.memory_info().rss for p in [root, *root.children(recursive=True)])


def two_documents(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Any, list[int], str, str]:
    editors, made, _ = rig(monkeypatch, tmp_path)
    calls: list[int] = []
    monkeypatch.setattr(editors, "_trimmer", lambda pid: calls.append(pid) or 1)
    first = start(editors, made, "writer", True)
    second = start(editors, made, "sheets", True)
    for number, session in enumerate(made, 1):
        session._editor_pid = lambda number=number: 1000 + number  # type: ignore[method-assign]
    return editors, calls, first, second


def test_only_a_document_out_of_view_for_a_while_is_trimmed_and_only_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-TRIM-01"""
    editors, calls, first, second = two_documents(monkeypatch, tmp_path)
    assert editors._active == second
    t0 = time.monotonic()
    editors._trim_round(t0)
    editors._trim_round(t0 + editors.TRIM_AFTER_SECONDS - 1)
    assert calls == []  # not hidden long enough
    editors._trim_round(t0 + editors.TRIM_AFTER_SECONDS + 1)
    assert calls == [1001]  # the first document (hidden), never the shown one
    editors._trim_round(t0 + 10 * editors.TRIM_AFTER_SECONDS)
    assert calls == [1001]  # once, not every round


def test_coming_back_into_view_resets_and_a_later_hiding_trims_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-TRIM-02"""
    editors, calls, first, second = two_documents(monkeypatch, tmp_path)
    t0 = time.monotonic()
    editors._trim_round(t0)
    editors._trim_round(t0 + 40)
    assert calls == [1001]
    editors.activate(first)
    editors._trim_round(t0 + 41)  # now the second is hidden, the first shown (and not trimmed)
    editors._trim_round(t0 + 80)
    assert calls == [1001, 1002]
    editors.activate(second)
    editors._trim_round(t0 + 81)
    editors._trim_round(t0 + 120)
    assert calls == [1001, 1002, 1001]  # the first was hidden again and gave its memory back again


def test_while_another_page_covers_the_editors_every_document_counts_as_hidden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """TEST-TRIM-03"""
    editors, calls, first, second = two_documents(monkeypatch, tmp_path)
    editors.set_overlay(True)
    t0 = time.monotonic()
    editors._trim_round(t0)
    editors._trim_round(t0 + 40)
    assert sorted(calls) == [1001, 1002]


def test_trimming_changes_no_state_of_the_documents(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-TRIM-04: nothing is closed, saved or marked saved."""
    editors, calls, first, second = two_documents(monkeypatch, tmp_path)
    before = [(s.id, s.state, s.document, s.destination) for s in editors._slots.values()]
    t0 = time.monotonic()
    editors._trim_round(t0)
    editors._trim_round(t0 + 60)
    assert calls
    assert before == [(s.id, s.state, s.document, s.destination) for s in editors._slots.values()]


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: working-set trimming is the Windows mechanism")
def test_trimming_really_returns_memory_and_the_process_keeps_working() -> None:
    """TEST-TRIM-05: a real child holding about 80 MB loses most of it from physical memory, then still answers."""
    code = (
        "import sys\\nblock = bytearray(80 * 1024 * 1024)\\nfor i in range(0, len(block), 4096): block[i] = 1\\n"
        "print('ready', flush=True)\\nsys.stdin.readline()\\nprint(sum(block[::4096]), flush=True)\\n"
    ).replace("\\n", "\n")
    child = subprocess.Popen(  # noqa: S603 - this interpreter and a fixed program text
        [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert child.stdout is not None and child.stdin is not None
        assert child.stdout.readline().strip() == "ready"
        before = tree_rss(child.pid)
        assert process_memory.trim_tree(child.pid) >= 1
        time.sleep(0.5)
        after = tree_rss(child.pid)
        assert before - after > 40 * 1024 * 1024, (before, after)
        child.stdin.write("go\n")
        child.stdin.flush()
        assert child.stdout.readline().strip() == str(80 * 1024 * 1024 // 4096)  # every page is still there
    finally:
        for process in [*psutil.Process(child.pid).children(recursive=True), psutil.Process(child.pid)]:
            process.kill()
        child.wait()
        child.stdin.close()
        child.stdout.close()


def test_trimming_an_unknown_process_is_harmless() -> None:
    """TEST-TRIM-06"""
    assert process_memory.trim_tree(4_000_000) == 0
