"""A document saved from the embedded editor is registered in Recent Documents (the owner's report: Recent was empty).

The editor agent and window are replaced by small fakes here and the Recent store by a recorder (its own database
behaviour is tested with the store); the file move and the digest are the real code. The real-window flow is covered
by scripts/qa/embedded_editor_dev_mode.py."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from engine.embed import manager as manager_module
from engine.embed.manager import EditorProblem, EmbeddedEditors
from jobs import recent


@pytest.fixture()
def registered(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    paths: list[Path] = []
    monkeypatch.setattr(recent, "record_opened", paths.append)
    return paths


class FakeAgent:
    def __init__(self, working: Path) -> None:
        self.working = working
        self.calls: list[str] = []

    def call(self, name: str, params: Any = None, timeout: float = 0) -> Any:
        self.calls.append(name)
        if name == "store_copy":
            (self.working / "document.docx").write_bytes(b"PK synthetic docx bytes")
        return True

    def verify_running(self) -> None:
        self.calls.append("verify_running")


def make_editors(working: Path) -> EmbeddedEditors:
    editors = EmbeddedEditors.__new__(EmbeddedEditors)
    editors.__init__(SimpleNamespace(), lambda: None, lambda pid: None)  # type: ignore[misc,arg-type,unused-ignore]
    session = SimpleNamespace(agent=FakeAgent(working), working=working, kind="writer", host=None)
    editors._session, editors._state = session, "ready"  # type: ignore[assignment]
    return editors


def test_save_as_registers_the_saved_file_in_recent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registered: list[Path]
) -> None:
    target = tmp_path / "Report.docx"
    monkeypatch.setattr(manager_module, "validate_output_path", lambda raw, suffix: Path(raw))
    editors = make_editors(tmp_path / "work")
    (tmp_path / "work").mkdir()
    assert editors.save(lambda suffix: str(target), save_as=True) == "saved"
    assert target.read_bytes() == b"PK synthetic docx bytes"
    assert registered == [target]


def test_a_cancelled_save_registers_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registered: list[Path]
) -> None:
    monkeypatch.setattr(manager_module, "validate_output_path", lambda raw, suffix: Path(raw))
    (tmp_path / "work").mkdir()
    editors = make_editors(tmp_path / "work")
    assert editors.save(lambda suffix: None, save_as=True) == "cancelled"
    assert registered == []


def test_a_refused_destination_registers_nothing(tmp_path: Path, registered: list[Path]) -> None:
    (tmp_path / "work").mkdir()
    editors = make_editors(tmp_path / "work")
    with pytest.raises(EditorProblem):
        editors.save(None, save_as=True)  # no dialog available
    assert registered == []


def test_a_failing_recent_store_never_fails_a_good_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "Safe.docx"
    monkeypatch.setattr(manager_module, "validate_output_path", lambda raw, suffix: Path(raw))

    def broken(_path: Path) -> None:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(recent, "record_opened", broken)
    (tmp_path / "work").mkdir()
    editors = make_editors(tmp_path / "work")
    assert editors.save(lambda suffix: str(target), save_as=True) == "saved"
    assert target.exists()


def test_a_second_save_registers_the_same_file_and_never_the_working_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registered: list[Path]
) -> None:
    target = tmp_path / "Twice.docx"
    monkeypatch.setattr(manager_module, "validate_output_path", lambda raw, suffix: Path(raw))
    (tmp_path / "work").mkdir()
    editors = make_editors(tmp_path / "work")
    editors.save(lambda suffix: str(target), save_as=True)
    editors.save(None)  # plain Save to the known destination
    assert registered == [target, target]
    assert all(tmp_path / "work" not in path.parents for path in registered)
