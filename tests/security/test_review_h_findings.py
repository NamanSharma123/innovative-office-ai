"""Regression tests for the P1-07 to P1-09 security review (findings H1 to H10) and private-folder checks."""

import ctypes
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from core import document_access, private_dirs
from core.document_access import AccessError, validate_document_path
from core.private_dirs import (
    PrivateDirectoryError,
    ensure_private_directory,
    verify_contents,
    verify_private_directory,
)
from jobs.process_runner import run_process_job
from jobs.registry import JobFailed, JobKind, JobStopped

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")
TESTS_ROOT = Path(__file__).resolve().parents[1]
EVERYONE = "*S-1-1-0"


def icacls(*arguments: str) -> None:
    subprocess.run(["icacls.exe", *arguments], check=True, capture_output=True)  # noqa: S603, S607


def refusal(path: Path) -> str:
    with pytest.raises(PrivateDirectoryError) as error:
        verify_private_directory(path)
    return str(error.value)


# H1 and private folders, with real access lists


@windows_only
def test_inherited_broadened_and_denying_lists_are_refused(tmp_path: Path) -> None:
    """TEST-SEC-09"""
    plain = tmp_path / "plain"
    plain.mkdir()
    assert refusal(plain) == "access_list_inherited"
    folder = ensure_private_directory(tmp_path / "private")
    icacls(str(folder), "/grant", f"{EVERYONE}:R")
    assert refusal(folder) == "access_list_too_broad"
    ensure_private_directory(folder)
    icacls(str(folder), "/deny", f"{EVERYONE}:(WD)")
    assert refusal(folder) == "access_list_too_broad"


@windows_only
def test_a_folder_owned_by_someone_else_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-SEC-09: H1. Another account cannot be created here, so the expected user is changed instead."""
    folder = ensure_private_directory(tmp_path / "private")
    monkeypatch.setattr(private_dirs, "_current_user_sid", lambda: "S-1-5-21-1-2-3-4444")
    assert refusal(folder) in {"unexpected_owner", "access_list_too_broad"}


@windows_only
@pytest.mark.parametrize(
    ("sddl", "code"),
    [
        ("O:S-1-5-21-9-9-9-9D:P(A;;FA;;;SY)", "unexpected_owner"),
        ("O:SYD:NO_ACCESS_CONTROL", "access_list_unreadable"),
        ("D:P(A;;FA;;;SY)", "access_list_unreadable"),
        ("O:SYD:P", "access_list_unreadable"),
        ('O:SYD:P(XA;;FA;;;SY;(Member_of {SID(BA)}))', "access_list_unreadable"),
        ("O:SYD:P(D;;FA;;;SY)", "access_list_too_broad"),
        ("O:SYD:P(A;;FA;;;WD)", "access_list_too_broad"),
        ("O:SYD:P(A;;FA;;;SY;extra;fields)", "access_list_too_broad"),
    ],
)
def test_unexpected_security_descriptions_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sddl: str, code: str
) -> None:
    """TEST-SEC-09"""
    monkeypatch.setattr(private_dirs, "_read_security", lambda _path: sddl)
    assert refusal(tmp_path) == code


@windows_only
def test_a_planted_file_with_its_own_access_list_is_found(tmp_path: Path) -> None:
    """TEST-SEC-09: H1. Restricting the folder does not change a protected child."""
    folder = tmp_path / "db"
    (folder / "nested").mkdir(parents=True)
    planted = folder / "nested" / "app.sqlite3"
    planted.write_bytes(b"x")
    icacls(str(planted), "/inheritance:r", "/grant", f"{EVERYONE}:F")
    ensure_private_directory(folder)
    with pytest.raises(PrivateDirectoryError, match="access_list_too_broad"):
        ensure_private_directory(folder, check_contents=True)
    planted.unlink()
    (folder / "nested" / "ordinary.txt").write_text("x", encoding="utf-8")
    ensure_private_directory(folder, check_contents=True)


@windows_only
def test_links_and_oversized_folders_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-SEC-09"""
    folder = ensure_private_directory(tmp_path / "private")
    (tmp_path / "elsewhere").mkdir()
    subprocess.run(  # noqa: S603 - fixed arguments, test-created paths
        ["cmd.exe", "/c", "mklink", "/J", str(folder / "link"), str(tmp_path / "elsewhere")],  # noqa: S607
        check=True, capture_output=True,
    )
    with pytest.raises(PrivateDirectoryError, match="link_inside"):
        verify_contents(folder)
    (folder / "link").rmdir()
    for index in range(3):
        (folder / f"{index}").write_bytes(b"")
    monkeypatch.setattr(private_dirs, "MAX_CHECKED_ENTRIES", 2)
    with pytest.raises(PrivateDirectoryError, match="too_many_entries"):
        verify_contents(folder)


class _Failing:
    """The real advapi32 with one function forced to report failure."""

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
    ("function", "result", "code"),
    [
        ("OpenProcessToken", 0, "token_unavailable"),
        ("GetTokenInformation", 0, "token_unavailable"),
        ("ConvertSidToStringSidW", 0, "token_unavailable"),
        ("ConvertStringSecurityDescriptorToSecurityDescriptorW", 0, "access_list_invalid"),
        ("GetSecurityDescriptorDacl", 0, "access_list_invalid"),
        ("SetNamedSecurityInfoW", 5, "access_list_not_applied"),
        ("GetNamedSecurityInfoW", 5, "access_list_unreadable"),
        ("ConvertSecurityDescriptorToStringSecurityDescriptorW", 0, "access_list_unreadable"),
    ],
)
def test_every_windows_call_failure_stops_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, function: str, result: int, code: str
) -> None:
    """TEST-SEC-09: injected API failures; no failure may leave a folder accepted."""
    real = private_dirs._advapi

    def failing() -> Any:
        if function == "GetTokenInformation":
            # The first call only asks for the size; both report failure here.
            return _Failing(real(), function, 0)
        return _Failing(real(), function, result)

    monkeypatch.setattr(private_dirs, "_advapi", failing)
    with pytest.raises(PrivateDirectoryError, match=code):
        ensure_private_directory(tmp_path / "private")


# H3, H4, H9


def document(folder: Path, name: str = "a.docx") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"x")
    return path


def code_for(path: Path) -> str:
    with pytest.raises(AccessError) as error:
        validate_document_path(str(path))
    return error.value.code


@windows_only
def test_a_file_whose_content_is_not_local_is_refused(tmp_path: Path) -> None:
    """TEST-NAT-02: H3, using the real Windows offline attribute."""
    path = document(tmp_path)
    kernel32 = ctypes.windll.kernel32
    assert kernel32.SetFileAttributesW(str(path), 0x1000)
    try:
        assert code_for(path) == "not_stored_locally"
    finally:
        kernel32.SetFileAttributesW(str(path), 0x80)
    assert validate_document_path(str(path))


@pytest.mark.parametrize(
    ("attributes", "tag", "code"),
    [
        (0x00400000, 0, "not_stored_locally"),
        (0x00040000, 0, "not_stored_locally"),
        (0x00000400, 0x8000001B, "special_file"),
        (0x00000400, 0x80000017, "special_file"),
        (0x00000400, 0x9000001A, None),
        (0x00000400, 0x9000701A, None),
        (0x00000020, 0, None),
    ],
)
def test_reparse_and_recall_rules(attributes: int, tag: int, code: str | None) -> None:
    """TEST-NAT-02: H3 policy (these reparse kinds cannot be created here)."""
    if code is None:
        document_access._check_attributes(attributes, tag)
    else:
        with pytest.raises(AccessError, match=code):
            document_access._check_attributes(attributes, tag)


def test_download_cache_copies_are_refused(tmp_path: Path) -> None:
    """TEST-NAT-02: H4"""
    assert code_for(document(tmp_path / "INetCache" / "IE")) == "download_cache"
    assert code_for(document(tmp_path / "Temporary Internet Files")) == "download_cache"


def test_the_file_dialog_starts_in_a_local_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """TEST-NAT-07: H4"""
    from ioai_launcher.shell import dialog_folder

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert dialog_folder() == str(tmp_path)
    (tmp_path / "Documents").mkdir()
    assert dialog_folder() == str(tmp_path / "Documents")


# H2 and H6, with real worker processes


def worker_kind(target: str) -> JobKind:
    return JobKind(target, 60, target=f"jobs_targets:{target}", python_paths=(TESTS_ROOT,))


@windows_only
def test_cancelling_a_flooding_worker_leaves_no_thread(tmp_path: Path) -> None:
    """TEST-JOB-01: H2"""
    temp = ensure_private_directory(tmp_path / "tmp")
    before = set(threading.enumerate())
    stop = threading.Event()
    seen: list[int] = []

    def report(value: int) -> None:
        seen.append(value)
        if not stop.is_set():
            # Let the bounded queue fill while the supervisor is busy, then cancel.
            time.sleep(1.5)
            stop.set()

    started = time.monotonic()
    with pytest.raises(JobStopped):
        run_process_job(worker_kind("chatter"), "d" * 32, {}, temp, stop, time.monotonic() + 60, report)
    assert seen and time.monotonic() - started < 15
    assert [thread for thread in threading.enumerate() if thread not in before and thread.is_alive()] == []
    assert list(temp.iterdir()) == []


@windows_only
def test_a_worker_that_never_reads_its_input_can_be_stopped(tmp_path: Path) -> None:
    """TEST-JOB-01: H6. The request is far larger than a pipe buffer."""
    temp = ensure_private_directory(tmp_path / "tmp")
    hang = tmp_path / "hang"
    hang.mkdir()
    # Shadows the worker module, so the process starts and never reads stdin.
    (hang / "sitecustomize.py").write_text("import time\ntime.sleep(120)\n", encoding="utf-8")
    kind = JobKind("stuck", 60, target="jobs_targets:succeed", python_paths=(hang,))
    before = set(threading.enumerate())
    started = time.monotonic()
    with pytest.raises((JobStopped, JobFailed)):
        run_process_job(
            kind, "e" * 32, {"value": "x" * 1_000_000}, temp, threading.Event(), time.monotonic() + 2, lambda _: None
        )
    assert 1.5 < time.monotonic() - started < 15
    assert [thread for thread in threading.enumerate() if thread not in before and thread.is_alive()] == []
