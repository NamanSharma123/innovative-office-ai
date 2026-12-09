"""The VISIBLE editor under the restricted launcher (TEST-VEIS, D3 / ADR 0005). Real LibreOffice, synthetic documents.

Skips are NOT RUN. LibreOffice windows open briefly; the test ends them itself.
"""

import ctypes
import json
import sys
import time
from ctypes import wintypes
from pathlib import Path

import docx
import psutil
import pytest
from editor_probe import stop_all, wait_for_window

from core.private_dirs import ensure_private_directory
from engine import editor, isolation
from engine.detect import detect
from engine.editor import launch_restricted_editor
from engine.workcopy import WorkCopies
from jobs.registry import JobFailed

ENGINE = detect()
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or ENGINE.state != "available", reason="NOT RUN: needs a tested LibreOffice on Windows"
)


def synthetic_docx(path: Path) -> Path:
    document = docx.Document()
    document.add_paragraph("synthetic text for the restricted visible editor")
    document.save(str(path))
    return path


def is_restricted(pid: int) -> bool:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.IsTokenRestricted.argtypes = [wintypes.HANDLE]
    process = kernel32.OpenProcess(0x1000, False, pid)  # query limited information
    assert process, "the editor process could not be inspected"
    token = wintypes.HANDLE()
    try:
        assert advapi32.OpenProcessToken(process, 0x0008, ctypes.byref(token)), "its token could not be read"
        return bool(advapi32.IsTokenRestricted(token))
    finally:
        if token:
            kernel32.CloseHandle(token)
        kernel32.CloseHandle(process)


def working_copy(tmp_path: Path) -> tuple[WorkCopies, str, Path]:
    source = synthetic_docx(ensure_private_directory(tmp_path / "user").joinpath("original.docx"))
    copies = WorkCopies(ensure_private_directory(tmp_path / "copies"))
    session = copies.open(source)
    return copies, session, source


def test_the_restricted_visible_editor_opens_a_working_copy_and_outlives_its_group(tmp_path: Path) -> None:
    """TEST-VEIS-01: a window is shown, its token is restricted, and it is still running after the launcher let go."""
    copies, session, source = working_copy(tmp_path)
    copy = copies.copy_path(session)
    profiles = ensure_private_directory(tmp_path / "profiles")
    before = source.read_bytes()
    launch_restricted_editor(ENGINE, profiles, copy)
    try:
        (editor_process, profile) = editor._restricted[-1]
        assert wait_for_window(profile, copy.name, 90), "the document window never appeared"
        assert editor_process.poll() is None
        assert is_restricted(editor_process.pid), "the editor is running with an unrestricted token"
        time.sleep(2)
        assert editor_process.poll() is None, "the editor ended when the launcher released its job"
        assert psutil.Process(editor_process.pid).is_running()
    finally:
        stop_all(profiles)
        editor._restricted.clear()
    assert source.read_bytes() == before, "the original changed"


PROBE = """
import json, os, sys
out = {}
def read(name, path):
    try:
        with open(path, "rb") as handle:
            handle.read(1)
        out[name] = True
    except OSError:
        out[name] = False
def write(name, path):
    try:
        with open(path, "wb") as handle:
            handle.write(b"x")
        out[name] = True
    except OSError:
        out[name] = False
read("read_original", sys.argv[2])
read("read_manifest", sys.argv[3])
read("read_other_session", sys.argv[4])
write("write_original_folder", sys.argv[5])
write("write_working", sys.argv[6])
write("write_session_root", sys.argv[7])
read("read_sibling_file", sys.argv[8])
write("write_parent", sys.argv[9])
open(sys.argv[1], "w").write(json.dumps(out))
"""


def test_the_visible_launcher_reaches_only_the_profile_and_the_working_folder(tmp_path: Path) -> None:
    """TEST-VEIS-02: the token the editor gets reads and writes only inside its two folders; the control reaches all."""
    from ioai_launcher.process_group import ProcessGroup

    assert ENGINE.program is not None
    python = next(ENGINE.program.glob("python-core-*/bin/python.exe"))
    copies, session, source = working_copy(tmp_path)
    other_copies = WorkCopies(ensure_private_directory(tmp_path / "other-copies"))
    other = other_copies.open(synthetic_docx(tmp_path / "user" / "second.docx"))
    copy = copies.copy_path(session)
    working, session_root = copy.parent, copy.parent.parent
    profile = ensure_private_directory(tmp_path / "profile")
    (profile / "probe.py").write_text(PROBE, encoding="utf-8")
    arguments = [
        str(profile / "out.json"), str(source), str(session_root / "manifest.json"), str(other_copies.copy_path(other)),
        str(source.parent / "planted.txt"), str(working / "planted.txt"), str(session_root / "planted.txt"),
        str(tmp_path / "sibling.txt"), str(tmp_path / "planted-in-parent.txt"),
    ]
    (tmp_path / "sibling.txt").write_text("another folder's file", encoding="utf-8")
    environment = isolation.engine_environment(ENGINE.program, profile)
    environment["PYTHONHOME"] = str(python.parent.parent)
    command = [str(python), "-B", str(profile / "probe.py"), *arguments]

    identifier = isolation.launch_identifier()
    isolation._add_access(profile, identifier)  # noqa: SLF001 - the same two grants as start_visible_editor
    isolation._add_access(working, identifier)  # noqa: SLF001
    # And the one entry the editor needs on the folder that holds its profile: listing only, not inherited.
    isolation._add_access(  # noqa: SLF001
        profile.parent, isolation.PRODUCT_EDITOR_SID, isolation._FOLDER_LISTING, isolation._NO_INHERIT  # noqa: SLF001
    )
    with ProcessGroup(process_limit=1) as group:
        process = isolation.spawn(
            group, command, environment, profile, identifier, None, visible=True, extra=(isolation.PRODUCT_EDITOR_SID,)
        )
        assert process.wait(60) == 0
    result = json.loads((profile / "out.json").read_text(encoding="utf-8"))
    assert result == {
        "read_original": False, "read_manifest": False, "read_other_session": False,
        "write_original_folder": False, "write_working": True, "write_session_root": False,
        "read_sibling_file": False, "write_parent": False,
    }, result

    # Control: the same probe, not restricted, reaches everything, so the test would notice if it proved nothing.
    control = tmp_path / "control.json"
    plain = [str(python), "-B", str(profile / "probe.py"), str(control), *arguments[1:]]
    with ProcessGroup() as group:
        assert group.spawn(plain, env=environment, cwd=str(profile)).wait(60) == 0
    assert all(json.loads(control.read_text(encoding="utf-8")).values())


def test_only_a_private_working_copy_is_opened_by_the_restricted_launcher(tmp_path: Path) -> None:
    """TEST-VEIS-03: a file anywhere else is refused before anything is started, and there is no fall-back."""
    elsewhere = synthetic_docx(ensure_private_directory(tmp_path / "docs").joinpath("report.docx"))
    profiles = ensure_private_directory(tmp_path / "profiles")
    before = len(editor._restricted)
    with pytest.raises(JobFailed, match="editor_not_started"):
        launch_restricted_editor(ENGINE, profiles, elsewhere)
    fake = ensure_private_directory(tmp_path / "x" / "session-" / "working")
    with pytest.raises(JobFailed, match="editor_not_started"):
        launch_restricted_editor(ENGINE, profiles, fake / "a.docx")
    assert len(editor._restricted) == before
    assert not list(profiles.iterdir())
