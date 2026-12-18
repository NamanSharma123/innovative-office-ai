"""Regression checks at the editor/broker boundary, using only disposable files and stub sessions."""

import threading
from pathlib import Path
from unittest.mock import Mock

import pytest

from core.document_access import AccessError
from engine import editor_agent
from engine.detect import Engine
from engine.embed import manager
from engine.embed.agent import AgentError
from engine.embed.manager import EditorProblem, EmbeddedEditors, _digest
from engine.embed.session import EmbeddedSession


def test_publication_and_repeat_save(tmp_path: Path) -> None:
    source, target = tmp_path / "working.docx", tmp_path / "chosen.docx"
    source.write_bytes(b"first")
    digest = EmbeddedEditors._publish(source, target, expected=None)
    assert digest == _digest(target)
    source.write_bytes(b"second")
    assert EmbeddedEditors._publish(source, target, expected=digest) == _digest(source)
    assert target.read_bytes() == b"second"


def test_hard_link_in_working_folder_is_never_published_or_overwritten(tmp_path: Path) -> None:
    outside, target = tmp_path / "outside.docx", tmp_path / "chosen.docx"
    outside.write_bytes(b"original")
    source = tmp_path / "working.docx"
    source.hardlink_to(outside)
    with pytest.raises(AccessError, match="special_file"):
        EmbeddedEditors._publish(source, target, expected=None)
    agent = editor_agent.Commands.__new__(editor_agent.Commands)
    agent.working = tmp_path
    with pytest.raises(editor_agent.Failure, match="bad_name"):
        agent.target("working", ".docx")
    assert outside.read_bytes() == b"original" and not target.exists()


def test_edit_during_copy_preserves_newer_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, target = tmp_path / "working.xlsx", tmp_path / "chosen.xlsx"
    source.write_bytes(b"new")
    target.write_bytes(b"original")
    original = manager.shutil.copyfileobj

    def copy(reader, writer):  # type: ignore[no-untyped-def]
        original(reader, writer)
        target.write_bytes(b"external edit")

    monkeypatch.setattr(manager.shutil, "copyfileobj", copy)
    with pytest.raises(EditorProblem, match="destination_changed"):
        EmbeddedEditors._publish(source, target, expected=_digest(target))
    assert target.read_bytes() == b"external edit"
    assert not list(tmp_path.glob("*.partial"))


def test_monitor_stops_only_owned_process_and_retains_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(manager, "POLL_SECONDS", 0)
    session = EmbeddedSession(Engine("missing"), tmp_path, tmp_path, lambda: None, lambda _: pytest.fail())
    session.working.mkdir(parents=True)
    file = session.working / "document.pptx"
    file.write_bytes(b"unsaved")
    agent, host, process = Mock(), Mock(), Mock()
    agent.verify_running.side_effect = AgentError("editor_not_isolated")
    session.agent, session.host, session.editor = agent, host, process
    editors = EmbeddedEditors(Mock(), lambda: None)
    editors._session = session
    stop = threading.Event()
    editors._poll(session, stop)
    assert stop.is_set() and editors.status()["reason"] == "editor_not_isolated"
    agent.call.assert_not_called()
    process.terminate.assert_called_once_with()
    agent.close.assert_called_once_with()
    host.stop.assert_called_once_with()
    assert file.read_bytes() == b"unsaved"
