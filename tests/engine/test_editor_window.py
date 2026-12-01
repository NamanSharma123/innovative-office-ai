"""The real LibreOffice window (TEST-ENG-07). Opens it briefly with a synthetic document. Windows only."""

import ctypes
import time
from ctypes import wintypes
from pathlib import Path

import docx
import psutil
import pytest

from engine import editor
from engine.detect import detect
from engine.editor import editor_command, editor_environment, launch_editor
from engine.profile import SETTINGS, write_hardened_profile

ENGINE = detect()
pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")


def processes_with(profile: Path) -> list[psutil.Process]:
    needle = profile.as_uri().lower()
    found = []
    for process in psutil.process_iter(["cmdline"]):
        if needle in " ".join(process.info["cmdline"] or []).lower():
            found.append(process)
    return found


def window_titles(process_ids: set[int]) -> list[str]:
    user32 = ctypes.windll.user32
    titles: list[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle: int, _: int) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        if owner.value in process_ids and user32.IsWindowVisible(wintypes.HWND(handle)):
            text = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(wintypes.HWND(handle), text, 512)
            titles.append(text.value)
        return True

    user32.EnumWindows(visit, 0)
    return titles


def test_the_native_editor_opens_a_hindi_document_and_leaves_it_unchanged(tmp_path: Path) -> None:
    profile = tmp_path / "editor-profile"
    profile.mkdir()
    source = tmp_path / "पत्र दिनांक.docx"
    document = docx.Document()
    document.add_paragraph("नमस्ते")
    document.save(str(source))
    before = source.read_bytes()
    started = time.monotonic()
    launch_editor(ENGINE, profile, source)
    try:
        matching: list[str] = []
        while time.monotonic() - started < 90 and not matching:
            ids = {process.pid for process in processes_with(profile)}
            # soffice.exe starts soffice.bin, which owns the window.
            for process in processes_with(profile):
                try:
                    ids |= {child.pid for child in process.children(recursive=True)}
                except psutil.Error:
                    continue
            matching = [title for title in window_titles(ids) if "पत्र दिनांक" in title]
            time.sleep(0.2)
        assert matching, "no LibreOffice window showed the document"
        print("editor window", matching[0], f"{(time.monotonic() - started) * 1000:.0f} ms")
        assert "Writer" in matching[0]
        created = list(profile.iterdir())
        assert len(created) == 1 and (created[0] / "user/registrymodifications.xcu").is_file()
    finally:
        # Test cleanup only: the product never kills the user's editor.
        tree = processes_with(profile)
        for process in list(tree):
            try:
                tree += process.children(recursive=True)
            except psutil.Error:
                continue
        for process in tree:
            try:
                process.kill()
            except psutil.Error:
                continue
        psutil.wait_procs(tree, timeout=15)
        for process, _ in editor._editors:
            process.wait(timeout=15)
        editor._editors.clear()
    assert source.read_bytes() == before


def test_editor_command_and_environment_are_safe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    command = editor_command(ENGINE, tmp_path, tmp_path / "-env:evil.docx")
    assert command[-1] == str(tmp_path / "-env:evil.docx") and Path(command[-1]).is_absolute()
    assert not any(item.startswith("--accept") for item in command)
    for name in ("PYTHONPATH", "PYTHONHOME", "URE_BOOTSTRAP", "UNO_PATH", "SAL_LOG"):
        monkeypatch.setenv(name, "x")
    environment = editor_environment()
    assert not {"PYTHONPATH", "PYTHONHOME", "URE_BOOTSTRAP", "UNO_PATH", "SAL_LOG"} & set(environment)


def test_the_profile_keeps_other_preferences_and_restores_ours(tmp_path: Path) -> None:
    write_hardened_profile(tmp_path)
    target = tmp_path / "user/registrymodifications.xcu"
    text = target.read_text(encoding="utf-8")
    weakened = text.replace(
        '"DisableMacrosExecution" oor:op="fuse"><value>true', '"DisableMacrosExecution" oor:op="fuse"><value>false'
    ).replace(
        "</oor:items>",
        '<item oor:path="/org.openoffice.Office.Common/View"><prop oor:name="Zoom"><value>140</value></prop></item>\n'
        "</oor:items>",
    )
    target.write_text(weakened, encoding="utf-8")
    write_hardened_profile(tmp_path)
    final = target.read_text(encoding="utf-8")
    assert final.count("DisableMacrosExecution") == 1
    assert '"DisableMacrosExecution" oor:op="fuse"><value>true' in final
    assert "140" in final
    assert len([1 for _ in SETTINGS]) == final.count('op="fuse"')
    target.write_text("not xml <", encoding="utf-8")
    write_hardened_profile(tmp_path)
    assert "DisableMacrosExecution" in target.read_text(encoding="utf-8")
