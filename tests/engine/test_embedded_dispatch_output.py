"""Opt-in real-engine dispatch checks using synthetic documents and independent file readers."""

from pathlib import Path

import docx
import openpyxl
import pytest
import test_embed_session as harness
from embed_support import Shell
from pptx import Presentation
from ui_input import focus, press, type_text

from engine.embed.agent import AgentError
from engine.embed.host import HostState

pytestmark = harness.pytestmark
shell = harness.shell
editor_of = harness.editor_of
end = harness.end


@pytest.mark.parametrize(("kind", "suffix"), [("writer", ".docx"), ("sheets", ".xlsx"), ("slides", ".pptx")])
def test_saved_dispatch_result(tmp_path: Path, shell: Shell, kind: str, suffix: str) -> None:
    session = harness.make_session(tmp_path, shell)
    try:
        harness.open_while_pumping(session, shell, kind)
        assert session.status().state is HostState.READY
        agent = session.agent
        assert agent is not None
        for command in ("macro:///Synthetic", "vnd.sun.star.script:Synthetic", ".uno:Open"):
            with pytest.raises(AgentError, match="unknown_command"):
                agent.call("dispatch", {"name": command, "arguments": {}})
        if kind == "writer":
            adopted, pids = editor_of(session)
            assert focus(adopted, pids)
            type_text("Formatting check", pids)
            shell.pump(0.5)
            assert agent.call("dispatch", {"name": "select_all", "arguments": {}}) is True
            assert agent.call("dispatch", {"name": "bold", "arguments": {}}) is True
        elif kind == "sheets":
            adopted, pids = editor_of(session)
            assert focus(adopted, pids)
            type_text("=2+3", pids)
            press("enter", pids=pids)
            press("up", pids=pids)
            assert agent.call("dispatch", {"name": "bold", "arguments": {}}) is True
        else:
            assert agent.call("store_copy", {"name": "before"}, timeout=60) > 0
            initial = len(Presentation(str(session.working / "before.pptx")).slides)
            assert agent.call("dispatch", {"name": "duplicate_slide", "arguments": {}}) is True
        shell.pump(0.5)
        assert agent.call("store_copy", {"name": "check"}, timeout=60) > 0
        saved = session.working / ("check" + suffix)
        assert saved.is_file()
        if kind == "writer":
            runs = [run for run in docx.Document(str(saved)).paragraphs[0].runs if run.text]
            assert "".join(run.text for run in runs) == "Formatting check"
            assert all(run.bold is True for run in runs)
        elif kind == "sheets":
            book = openpyxl.load_workbook(saved)
            assert book.active["A1"].value == "=2+3" and book.active["A1"].font.bold
            assert openpyxl.load_workbook(saved, data_only=True).active["A1"].value == 5
        else:
            assert len(Presentation(str(saved)).slides) == initial + 1
    finally:
        end(session)
