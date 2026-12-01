"""Regression tests for the 2026-11-27 incident in which a test saved a file into the real Documents folder."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import personal_guard
import pytest
from personal_guard import PersonalFolderAccess, is_personal, personal_folders

NATIVE = Path(__file__).resolve().parents[1] / "native"


def test_the_real_personal_folders_are_protected_without_being_touched() -> None:
    """TEST-SEC-26: string checks only."""
    for name in ("Documents", "Downloads", "Desktop"):
        assert is_personal(Path.home() / name / "anything.docx")
        assert is_personal(str(Path.home() / name).upper()) == (sys.platform == "win32")
    assert not is_personal(Path.home() / "AppData" / "Local" / "Temp" / "x")
    assert not is_personal(str(Path.home() / "DocumentsBackup"))
    assert len(personal_folders(Path("X:/home"))) == 12
    for real in personal_guard.known_folder_paths():
        assert is_personal(real + os.sep + "x.docx") and is_personal("\\\\?\\" + real + os.sep + "x.docx")


def test_file_operations_in_a_protected_folder_fail_before_happening(tmp_path: Path) -> None:
    """TEST-SEC-26: a synthetic folder stands in for a personal one."""
    folder = tmp_path / "pretend-Documents"
    folder.mkdir()
    (folder / "own.txt").write_text("keep", encoding="utf-8")
    source = tmp_path / "source.txt"
    source.write_text("x", encoding="utf-8")
    personal_guard.protect([str(folder)])
    try:
        actions = (
            lambda: (folder / "Untitled.docx").write_bytes(b"x"),
            lambda: (folder / "own.txt").read_bytes(),
            lambda: (folder / "own.txt").unlink(),
            lambda: os.rename(source, folder / "moved.txt"),  # noqa: PTH104
            lambda: shutil.copyfile(source, folder / "copy.txt"),
            lambda: list(os.scandir(folder)),
            lambda: os.link(source, folder / "linked.txt"),  # noqa: PTH200
            lambda: subprocess.run([sys.executable, "-V", str(folder / "own.txt")], check=False),  # noqa: S603
        )
        for action in actions:
            with pytest.raises(PersonalFolderAccess):
                action()
    finally:
        personal_guard._protected.pop()
    assert [item.name for item in folder.iterdir()] == ["own.txt"] and source.is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")
def test_the_dialog_harness_refuses_paths_outside_its_temporary_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-SEC-26: refused before any window message is sent."""
    monkeypatch.syspath_prepend(str(NATIVE))
    import desktop_harness

    desktop_harness.SANDBOX_ROOT = None
    with pytest.raises(RuntimeError, match="outside the test sandbox"):
        desktop_harness.require_sandboxed(str(tmp_path / "a.docx"))
    monkeypatch.setattr(desktop_harness, "SANDBOX_ROOT", tmp_path / "sandbox")
    desktop_harness.require_sandboxed(str(tmp_path / "sandbox" / "inner" / "a.docx"))
    for outside in (
        str(Path.home() / "Documents" / "Untitled.docx"),
        str(tmp_path / "sandbox" / ".." / "a.docx"),
        "Untitled.docx",
    ):
        with pytest.raises(RuntimeError, match="outside the test sandbox"):
            desktop_harness.require_sandboxed(outside)
    with pytest.raises(RuntimeError, match="outside the test sandbox"):
        desktop_harness._answer_dialog(0, str(Path.home() / "Desktop" / "a.docx"))


def test_the_harness_redirects_dialogs_and_installs_the_guard() -> None:
    """TEST-SEC-26: the two protections that stopped a repeat must not be removed."""
    text = (NATIVE / "desktop_harness.py").read_text(encoding="utf-8")
    assert "shell.dialog_folder = lambda: str(sandbox)" in text
    assert "personal_guard.install()" in text
    assert "require_sandboxed(path)" in text
    assert "personal_guard.install()" in (NATIVE.parent / "conftest.py").read_text(encoding="utf-8")
