"""Regression tests for the P1-10 security review (findings J4, J5, J7, J9, J10, J11)."""

import hashlib
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from core import trusted_path
from core.document_access import AccessError, validate_document_path, validate_output_path
from core.trusted_path import CHANGE_CONTENT, REPLACE_CHILD, TRUSTED_SIDS, entries_allow_change, is_protected_program
from engine import detect as detection
from engine import editor
from engine.detect import Engine, detect
from engine.netguard import NetworkProtection
from engine.service import EngineService, file_digest
from jobs.registry import JobFailed

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")
ADMINS, USERS, OTHER = "S-1-5-32-544", "S-1-5-32-545", "S-1-5-11"
FILES = ("soffice.exe", "soffice.bin", "python.exe")


def test_a_swapped_new_document_is_not_opened(tmp_path: Path) -> None:
    """TEST-SEC-31: J4."""
    document = tmp_path / "new.docx"
    document.write_bytes(b"what the application wrote")
    expected = file_digest(document)
    assert expected == hashlib.sha256(b"what the application wrote").hexdigest()
    launched: list[Path] = []
    service = EngineService(Engine("available"), tmp_path, tmp_path, lambda *args: launched.append(args[2]))
    # The network gate runs first on every launch; it has its own tests (test_netguard.py).
    service.network_protection = lambda: NetworkProtection("protected")  # type: ignore[method-assign]
    document.write_bytes(b"someone else's content")
    with pytest.raises(AccessError, match="file_changed"):
        service._launch(document, expected_sha256=expected)
    assert launched == []


@pytest.mark.parametrize(
    ("owner", "entries", "rights", "unsafe"),
    [
        (ADMINS, [(0, 0, 0x1F01FF, ADMINS), (0, 0, 0x1200A9, USERS)], CHANGE_CONTENT, False),
        (ADMINS, [(0, 0, 0x1301BF, OTHER)], CHANGE_CONTENT, True),
        (ADMINS, [(0, 0, 0x2, USERS)], CHANGE_CONTENT, True),
        (ADMINS, [(0, 0, 0x40000000, USERS)], CHANGE_CONTENT, True),
        (ADMINS, [(0, 0x08, 0x1301BF, OTHER)], CHANGE_CONTENT, False),
        (ADMINS, [(0, 0, 0x10000000, "S-1-3-0")], CHANGE_CONTENT, False),
        (ADMINS, [(9, 0, 0, "")], CHANGE_CONTENT, True),
        (ADMINS, [(1, 0, 0x2, USERS)], CHANGE_CONTENT, False),
        (USERS, [], CHANGE_CONTENT, True),
        # A drive root that lets users create folders does not let them replace existing ones.
        (ADMINS, [(0, 0, 0x4, OTHER)], REPLACE_CHILD, False),
        (ADMINS, [(0, 0, 0x40, OTHER)], REPLACE_CHILD, True),
    ],
)
def test_who_may_change_a_program_folder(
    owner: str, entries: list[tuple[int, int, int, str]], rights: int, unsafe: bool
) -> None:
    """TEST-SEC-32: J5 rules."""
    assert entries_allow_change(owner, entries, rights) is unsafe


@windows_only
def test_the_installed_engine_is_protected_and_a_user_folder_is_not(tmp_path: Path) -> None:
    """TEST-SEC-32: J5 with the real access lists on this machine."""
    for name in FILES:
        (tmp_path / name).write_bytes(b"MZ")
    assert not is_protected_program(tmp_path, FILES)
    assert not is_protected_program(tmp_path / "absent", FILES)
    installed = detect()
    if installed.state == "missing":
        pytest.skip("NOT RUN: LibreOffice not installed")
    assert installed.program is not None and installed.state == "available"
    assert is_protected_program(installed.program, FILES)
    assert TRUSTED_SIDS


@windows_only
def test_unreadable_security_means_untrusted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-SEC-32"""

    def unreadable(_: Path) -> Any:
        raise OSError("unreadable_security")

    monkeypatch.setattr(trusted_path, "read_security", unreadable)
    assert not is_protected_program(tmp_path, ())


@windows_only
@pytest.mark.parametrize(
    ("version", "protected", "state"),
    [
        ((26, 8, 3, 1), True, "available"),
        ((26, 8, 3, 1), False, "untrusted"),
        ((26, 8, 2, 1), True, "unsupported"),
        ((26, 9, 0, 1), True, "unsupported"),
        ((27, 8, 3, 1), True, "unsupported"),
    ],
)
def test_only_a_tested_release_in_a_protected_folder_is_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: tuple[int, int, int, int], protected: bool, state: str
) -> None:
    """TEST-SEC-32: J5 and J11. Version and folder answers are substituted."""
    for name in FILES:
        (tmp_path / name).write_bytes(b"MZ")
    monkeypatch.setattr(detection, "file_version", lambda _: version)
    monkeypatch.setattr(detection, "is_protected_program", lambda *_: protected)
    assert detect([tmp_path]).state == state


def test_an_editor_that_exits_at_once_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-SEC-30: no false "editor started". A harmless program that exits stands in for the editor."""
    monkeypatch.setattr(editor, "editor_command", lambda *_: [sys.executable, "-c", "raise SystemExit(1)"])
    # The check returns as soon as the process has ended; a longer window keeps a busy machine from failing the test.
    monkeypatch.setattr(editor, "START_CHECK_SECONDS", 30.0)
    with pytest.raises(JobFailed, match="editor_not_started"):
        editor.launch_editor(Engine("available", program=tmp_path), tmp_path, tmp_path / "a.docx")
    editor._editors.clear()
    assert editor.remove_unused_profiles(tmp_path) == 1


def test_profile_cleanup_only_removes_its_own_unused_folders(tmp_path: Path) -> None:
    """TEST-SEC-30: J6 and J7."""
    (tmp_path / f"editor-{'a' * 32}").mkdir()
    (tmp_path / "keep").mkdir()
    (tmp_path / "editor-notes").mkdir()
    assert editor.remove_unused_profiles(tmp_path) == 1
    assert sorted(item.name for item in tmp_path.iterdir()) == ["editor-notes", "keep"]
    assert editor.remove_unused_profiles(tmp_path / "absent") == 0


def code_of(action: Any) -> str:
    with pytest.raises(AccessError) as error:
        action()
    return str(error.value.code)


@windows_only
def test_rules_hold_for_real_names_and_every_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-NAT-02: J9. A junction and, by substituted attributes, a special reparse folder."""
    cache = tmp_path / "INetCache"
    cache.mkdir()
    assert code_of(lambda: validate_output_path(str(cache / "a.docx"), ".docx")) == "download_cache"
    short = subprocess.run(  # noqa: S603 - fixed command, test-created path
        ["cmd.exe", "/c", f'for %I in ("{cache}") do @echo %~sI'], capture_output=True, text=True,  # noqa: S607
        check=True,
    ).stdout.strip()
    if short and "~" in Path(short).name:
        assert code_of(lambda: validate_output_path(str(Path(short) / "a.docx"), ".docx")) == "download_cache"
    folder = tmp_path / "special"
    folder.mkdir()
    (folder / "a.docx").write_bytes(b"x")
    original = Path.lstat

    class Special:
        def __init__(self, info: Any) -> None:
            self._info = info
            self.st_file_attributes = 0x400
            self.st_reparse_tag = 0x80000017

        def __getattr__(self, name: str) -> Any:
            return getattr(self._info, name)

    monkeypatch.setattr(Path, "lstat", lambda self: Special(original(self)) if self == folder else original(self))
    assert code_of(lambda: validate_document_path(str(folder / "a.docx"))) == "special_file"
    assert code_of(lambda: validate_output_path(str(folder / "b.docx"), ".docx")) == "special_file"


def test_only_known_numbers_are_kept_from_the_engine_reply() -> None:
    """TEST-SEC-33: J10."""
    from engine.service import _TIMING_KEYS

    reply = {"engine_start_ms": 1, "create_ms": "x", "reopen_ms": True, "name": "spoof", "editor_started": True}
    assert {key: reply[key] for key in _TIMING_KEYS if type(reply.get(key)) is int} == {"engine_start_ms": 1}


class _Failing:
    """A real Windows library with one function forced to report failure."""

    def __init__(self, real: Any, name: str, result: int) -> None:
        self._real, self._name, self._result = real, name, result

    def __getattr__(self, name: str) -> Any:
        if name != self._name:
            return getattr(self._real, name)

        class Forced:
            argtypes: Any = None
            restype: Any = None

            def __call__(_self, *_: Any) -> int:
                return self._result

        return Forced()


@windows_only
@pytest.mark.parametrize(
    ("function", "result"),
    [("GetNamedSecurityInfoW", 5), ("GetAclInformation", 0), ("GetAce", 0), ("ConvertSidToStringSidW", 0)],
)
def test_every_failed_security_query_means_untrusted(
    monkeypatch: pytest.MonkeyPatch, function: str, result: int
) -> None:
    """TEST-SEC-32: injected API failures while reading a folder that is otherwise trusted."""
    import ctypes

    system = Path(r"C:\Windows\System32")
    real = ctypes.WinDLL

    def library(name: str, *args: Any, **kwargs: Any) -> Any:
        loaded = real(name, *args, **kwargs)
        return _Failing(loaded, function, result) if name == "advapi32" else loaded

    monkeypatch.setattr(ctypes, "WinDLL", library)
    with pytest.raises(OSError, match="unreadable_security"):
        trusted_path.read_security(system)
    assert not is_protected_program(system, ())


def test_command_lines_that_name_a_personal_folder_are_blocked() -> None:
    """TEST-SEC-26: string checks only."""
    from personal_guard import mentions_personal

    folder = str(Path.home() / "Documents")
    assert mentions_personal(f'tool.exe "{folder}\\a b.docx"') and mentions_personal(f"tool.exe {folder}")
    assert not mentions_personal(f"tool.exe {folder}Backup\\a.docx") and not mentions_personal(None)


def test_a_profile_of_a_launch_in_progress_is_not_deleted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-SEC-36: review L1. A concurrent launch must not delete a profile LibreOffice has not yet named."""
    import threading

    mine = tmp_path / f"editor-{'b' * 32}"
    mine.mkdir()
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])  # noqa: S603
    monkeypatch.setattr(editor, "_editors", [(sleeper, mine)])
    try:
        # Its command line does not mention the profile, as in the moment before LibreOffice starts.
        assert editor._in_use(mine) is False
        assert editor.remove_unused_profiles(tmp_path) == 0 and mine.is_dir()
        # And cleanup waits while a launch holds the lock instead of interleaving with it.
        finished = threading.Event()
        other = tmp_path / f"editor-{'c' * 32}"
        other.mkdir()
        with editor._launch_lock:
            worker = threading.Thread(target=lambda: (editor.remove_unused_profiles(tmp_path), finished.set()))
            worker.start()
            assert not finished.wait(0.5), "cleanup ran during a launch"
            assert other.is_dir()
        worker.join(timeout=10)
        assert finished.is_set() and not other.exists() and mine.is_dir()
    finally:
        sleeper.kill()
        sleeper.wait()
