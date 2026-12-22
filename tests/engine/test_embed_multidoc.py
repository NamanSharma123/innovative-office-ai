"""TEST-EMB-50..60: several documents open at once. Fake sessions: no LibreOffice is started here. The real behaviour
(three editors in one window, switching, memory) is measured separately in the installed application."""

import threading
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from core import memory_budget
from engine.embed import manager as module
from engine.embed.host import HostState, Region

REGION = Region(x=0, y=0, width=800, height=600, viewport_width=1280)


class FakeSession:
    def __init__(self, modified: bool = False) -> None:
        self.kind = ""
        self.closed = threading.Event()
        self.host = Mock()
        self.regions: list[Region] = []
        self.agent = Mock()
        self.agent.take_request.return_value = None
        self.agent.call.side_effect = lambda name, *a, **k: {"modified": self.modified} if name == "state" else {}
        self.modified = modified

    def _editor_pid(self) -> int | None:
        return None

    def open_untitled(self, kind: str, region: Region | None = None) -> Any:
        self.kind = kind
        return SimpleNamespace(shown=1.0, editor_started=0.5, agent_ready=0.6, document_created=0.7, placed=0.9)

    def set_region(self, region: Region) -> None:
        self.regions.append(region)

    def status(self) -> Any:
        return SimpleNamespace(state=HostState.READY, reason="", unresponsive_seconds=0.0)

    def close(self, discard: bool = True) -> None:
        self.closed.set()

    def stop_untrusted(self) -> None:
        self.closed.set()


def make(monkeypatch: pytest.MonkeyPatch, *, fits: Any = lambda need, now: True) -> Any:
    service = SimpleNamespace(
        engine=SimpleNamespace(state="available", program="soffice"),
        network_protection=lambda: SimpleNamespace(protected=True),
    )
    monkeypatch.setattr(memory_budget, "fits", fits)
    monkeypatch.setattr(module, "POLL_SECONDS", 3600)  # the poller is not what is tested here
    editors = module.EmbeddedEditors(service, lambda: None)  # type: ignore[arg-type]
    made: list[FakeSession] = []

    def new() -> FakeSession:
        made.append(FakeSession())
        return made[-1]

    monkeypatch.setattr(editors, "_new_session", new)
    return editors, made


def wait_ready(editors: Any, identifier: str) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if editors._slots[identifier].state == "ready":
            return
        time.sleep(0.01)
    pytest.fail("document did not become ready")


def open_three(editors: Any) -> list[str]:
    ids = []
    for kind in ("writer", "sheets", "slides"):
        identifier = editors.start(kind, REGION)
        wait_ready(editors, identifier)
        ids.append(identifier)
    return ids


def test_three_documents_are_open_and_only_the_newest_is_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-50"""
    editors, made = make(monkeypatch)
    writer, sheets, slides = open_three(editors)
    status = editors.status()
    assert [tab["kind"] for tab in status["documents"]] == ["writer", "sheets", "slides"]
    assert status["active"] == slides and status["kind"] == "slides"
    assert len({id(session) for session in made}) == 3  # one isolated editor each, none shared
    made[0].host.set_overlay_open.assert_called_with(True)  # parked, not closed
    made[1].host.set_overlay_open.assert_called_with(True)
    assert not made[2].host.set_overlay_open.called or made[2].host.set_overlay_open.call_args.args == (False,)
    assert not any(session.closed.is_set() for session in made)
    assert writer != sheets != slides


def test_switching_shows_one_and_parks_the_other_without_saving_or_closing(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-51"""
    editors, made = make(monkeypatch)
    writer, sheets, slides = open_three(editors)
    made[0].modified = True
    editors.activate(writer)
    assert editors.status()["active"] == writer
    made[0].host.set_overlay_open.assert_called_with(False)  # shown again
    made[2].host.set_overlay_open.assert_called_with(True)   # the one that was shown is parked
    assert made[0].regions and made[0].regions[-1] == REGION  # placed where the page asked
    assert not any(session.closed.is_set() for session in made)
    for session in made:
        names = [c.args[0] for c in session.agent.call.call_args_list if c.args]
        assert "store_copy" not in names and "mark_saved" not in names


def test_unknown_or_malformed_document_ids_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-52"""
    editors, _ = make(monkeypatch)
    open_three(editors)
    before = editors.status()["active"]
    with pytest.raises(module.EditorProblem) as problem:
        editors.activate("doc-0000000000000000")
    assert problem.value.status == 404
    assert editors.status()["active"] == before


def test_commands_go_only_to_the_shown_document(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-53"""
    editors, made = make(monkeypatch)
    writer, _, _ = open_three(editors)
    editors.activate(writer)
    editors.command("bold", {})
    dispatched = [s for s in made if [c for c in s.agent.call.call_args_list if c.args and c.args[0] == "dispatch"]]
    assert dispatched == [made[0]]


def test_closing_one_document_leaves_the_others_and_shows_a_neighbour(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-54"""
    editors, made = make(monkeypatch)
    writer, sheets, slides = open_three(editors)
    editors.close(True, slides)  # the shown one
    status = editors.status()
    assert status["active"] == sheets and [t["id"] for t in status["documents"]] == [writer, sheets]
    assert made[2].closed.is_set() and not made[0].closed.is_set() and not made[1].closed.is_set()
    made[1].host.set_overlay_open.assert_called_with(False)
    editors.close(True, writer)  # a parked one: the shown one does not change
    assert editors.status()["active"] == sheets and made[0].closed.is_set()


def test_unsaved_document_is_not_closed_without_discard_and_nothing_else_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST-EMB-55: cancel keeps the work; only an explicit discard closes it."""
    editors, made = make(monkeypatch)
    writer, sheets, _ = open_three(editors)
    made[0].modified = True
    with pytest.raises(module.EditorProblem) as problem:
        editors.close(False, writer)
    assert problem.value.code == "unsaved_changes"
    assert not made[0].closed.is_set() and len(editors.status()["documents"]) == 3
    editors.close(False, sheets)  # an unmodified one closes without asking
    assert made[1].closed.is_set()
    editors.close(True, writer)
    assert made[0].closed.is_set()


def test_the_number_of_documents_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-56"""
    editors, _ = make(monkeypatch)
    for _ in range(module.MAX_DOCUMENTS):
        wait_ready(editors, editors.start("writer", REGION))
    with pytest.raises(module.EditorRefused) as refusal:
        editors.start("writer", REGION)
    assert refusal.value.code == "too_many_documents"
    assert len(editors.status()["documents"]) == module.MAX_DOCUMENTS


def test_another_document_is_refused_when_memory_is_short_but_the_first_is_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-57: the first document is never blocked by this check; open documents are never closed by it."""
    editors, made = make(monkeypatch, fits=lambda need, now: False)
    first = editors.start("writer", REGION)
    wait_ready(editors, first)
    with pytest.raises(module.EditorRefused) as refusal:
        editors.start("sheets", REGION)
    assert refusal.value.code == "not_enough_memory"
    assert len(made) == 1 and not made[0].closed.is_set()
    assert editors.status()["active"] == first


def test_untitled_documents_are_numbered_and_never_share_a_title(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-58"""
    editors, _ = make(monkeypatch)
    for _ in range(3):
        wait_ready(editors, editors.start("writer", REGION))
    assert [tab["title"] for tab in editors.status()["documents"]] == ["Untitled", "Untitled 2", "Untitled 3"]


def test_a_failed_start_does_not_hold_a_place_and_other_documents_survive(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-59"""
    editors, made = make(monkeypatch)
    good = editors.start("writer", REGION)
    wait_ready(editors, good)

    def broken(kind: str, region: Any = None) -> Any:
        raise module.SessionError("editor_start_failed")

    original = editors._new_session

    def new_broken() -> FakeSession:
        session = original()
        session.open_untitled = broken  # type: ignore[method-assign]
        return session

    monkeypatch.setattr(editors, "_new_session", new_broken)
    bad = editors.start("sheets", REGION)
    deadline = time.monotonic() + 5
    while editors._slots[bad].state == "starting" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert editors._slots[bad].state == "failed" and editors._slots[bad].reason == "editor_start_failed"
    assert not made[0].closed.is_set()
    editors.close(True, bad)
    assert [tab["id"] for tab in editors.status()["documents"]] == [good]


def test_shutdown_ends_every_editor(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-60"""
    editors, made = make(monkeypatch)
    open_three(editors)
    editors.shutdown()
    assert all(session.closed.is_set() for session in made) and editors.status()["documents"] == []
    with pytest.raises(module.EditorRefused):
        editors.start("writer", REGION)


def test_the_need_for_another_document_follows_the_editors_that_run_and_stays_inside_its_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST-EMB-61: measured, not guessed; never below the floor, never above the ceiling; the reserve is untouched."""
    editors, made = make(monkeypatch)
    wait_ready(editors, editors.start("writer", REGION))
    made[0]._editor_pid = lambda: 4242  # type: ignore[attr-defined]
    mb = memory_budget.MB
    for private, expected in ((50 * mb, module.DOCUMENT_FLOOR_BYTES), (200 * mb, 300 * mb),
                              (900 * mb, module.DOCUMENT_CEILING_BYTES)):
        info = SimpleNamespace(private=private)
        monkeypatch.setattr(module.psutil, "Process", lambda pid, info=info: SimpleNamespace(memory_info=lambda: info))
        with editors._lock:
            assert editors._document_need() == expected
    assert memory_budget.reserve(8 * 1024 * mb) == 512 * mb  # not lowered


def test_an_editor_that_cannot_be_measured_gives_the_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-62"""
    editors, made = make(monkeypatch)
    wait_ready(editors, editors.start("writer", REGION))
    made[0]._editor_pid = lambda: 4242  # type: ignore[attr-defined]

    def gone(pid: int) -> Any:
        raise module.psutil.NoSuchProcess(pid)

    monkeypatch.setattr(module.psutil, "Process", gone)
    with editors._lock:
        assert editors._document_need() == module.DOCUMENT_FLOOR_BYTES


def test_an_editor_that_draws_nothing_is_asked_to_show_itself_again_a_bounded_number_of_times(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST-EMB-71: the blank editing area is healed by the editor's own re-show, never by touching the document."""
    editors, made = make(monkeypatch)  # make() parks the poller; it is started again here
    monkeypatch.setattr(module, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(module, "REPAINT_SPACING_SECONDS", 0.02)
    made_host_unpainted = SimpleNamespace(painted=False)
    original = FakeSession.__init__

    def unpainted(self: FakeSession, modified: bool = False) -> None:
        original(self, modified)
        self.host.status.return_value = made_host_unpainted

    monkeypatch.setattr(FakeSession, "__init__", unpainted)
    editors.start("writer", REGION)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any(
        call.args[0] == "reshow" for session in made for call in session.agent.call.call_args_list
    ):
        time.sleep(0.01)
    time.sleep(0.4)
    names = [call.args[0] for call in made[0].agent.call.call_args_list]
    assert names.count("reshow") == module.REPAINT_ATTEMPTS  # tried, then left alone
    assert "save" not in names and "dispatch" not in names and "store_copy" not in names


def test_an_editor_that_draws_is_never_asked_to_show_itself_again(monkeypatch: pytest.MonkeyPatch) -> None:
    editors, made = make(monkeypatch)
    monkeypatch.setattr(module, "POLL_SECONDS", 0.01)
    editors.start("writer", REGION)
    time.sleep(0.3)
    assert made and "reshow" not in [call.args[0] for call in made[0].agent.call.call_args_list]


def test_the_time_to_a_ready_editor_is_logged_without_names_or_paths(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """TEST-EMB-72: the measurements p50/p95/p99 of the installed application come from these events."""
    editors, _ = make(monkeypatch)
    with caplog.at_level("INFO", logger="ioai.embed"):
        identifier = editors.start("writer", REGION)
        wait_ready(editors, identifier)
    events = [record for record in caplog.records if record.getMessage() == "editor_ready"]
    assert len(events) == 1
    fields = getattr(events[0], "ioai_fields", None) or {}
    text = str(fields) + events[0].getMessage()
    assert "writer" in text and "total" in text
    assert "\\" not in text and ".docx" not in text
