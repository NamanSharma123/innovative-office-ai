"""EXPERIMENT ONLY (ADR 0002, task P1-10 isolation). Not product code, never packaged, not a sandbox decision.

Runs a program inside a per-user AppContainer with NO capabilities (no network, no file access except folders
explicitly granted), assigned to a job object while suspended. The AppContainer profile is created for the run and
deleted afterwards. Nothing here weakens a Windows protection: only folders created by the experiment are granted.
"""

import ctypes
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

import psutil

from ioai_launcher.process_group import ProcessGroup

_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_ATTRIBUTE_SECURITY_CAPABILITIES = 0x00020009
_STARTF_USESTDHANDLES = 0x00000100
_ALREADY_EXISTS = 0x800700B7


class _SecurityCapabilities(ctypes.Structure):
    _fields_ = [("sid", ctypes.c_void_p), ("capabilities", ctypes.c_void_p), ("count", wintypes.DWORD),
                ("reserved", wintypes.DWORD)]


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
        ("title", wintypes.LPWSTR), ("x", wintypes.DWORD), ("y", wintypes.DWORD), ("x_size", wintypes.DWORD),
        ("y_size", wintypes.DWORD), ("x_chars", wintypes.DWORD), ("y_chars", wintypes.DWORD),
        ("fill", wintypes.DWORD), ("flags", wintypes.DWORD), ("show", wintypes.WORD),
        ("reserved_size", wintypes.WORD), ("reserved_bytes", ctypes.c_void_p), ("stdin", ctypes.c_void_p),
        ("stdout", ctypes.c_void_p), ("stderr", ctypes.c_void_p),
    ]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [("startup", _StartupInfo), ("attributes", ctypes.c_void_p)]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [("process", ctypes.c_void_p), ("thread", ctypes.c_void_p), ("pid", wintypes.DWORD),
                ("tid", wintypes.DWORD)]


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_userenv = ctypes.WinDLL("userenv")
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_userenv.CreateAppContainerProfile.argtypes = [
    wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(ctypes.c_void_p),
]
_userenv.CreateAppContainerProfile.restype = ctypes.c_long
_userenv.DeriveAppContainerSidFromAppContainerName.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
_userenv.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long
_userenv.DeleteAppContainerProfile.argtypes = [wintypes.LPCWSTR]
_advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
_kernel32.InitializeProcThreadAttributeList.argtypes = [
    ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)
]
_kernel32.UpdateProcThreadAttribute.argtypes = [
    ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
    ctypes.c_void_p,
]
_kernel32.CreateProcessW.argtypes = [
    wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD,
    ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(_StartupInfoEx), ctypes.POINTER(_ProcessInformation),
]
_kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
_kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
_kernel32.SetHandleInformation.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
_kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, wintypes.UINT]


class AppContainer:
    """A throw-away AppContainer. Use as a context manager so the profile is always deleted."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.sid = ctypes.c_void_p()
        self.sid_text = ""

    def __enter__(self) -> AppContainer:
        code = _userenv.CreateAppContainerProfile(self.name, self.name, "IOAI experiment", None, 0,
                                                  ctypes.byref(self.sid))
        if code & 0xFFFFFFFF == _ALREADY_EXISTS:
            code = _userenv.DeriveAppContainerSidFromAppContainerName(self.name, ctypes.byref(self.sid))
        if code != 0:
            raise OSError(f"AppContainer profile: HRESULT {code & 0xFFFFFFFF:#x}")
        text = wintypes.LPWSTR()
        _advapi32.ConvertSidToStringSidW(self.sid, ctypes.byref(text))
        self.sid_text = text.value or ""
        return self

    def __exit__(self, *_: object) -> None:
        _userenv.DeleteAppContainerProfile(self.name)

    def grant(self, folder: Path, rights: str = "(OI)(CI)M") -> None:
        """Only folders this experiment created."""
        subprocess.run(  # noqa: S603 - fixed program, our own new folder
            ["icacls.exe", str(folder), "/grant", f"*{self.sid_text}:{rights}"], check=True, capture_output=True  # noqa: S607
        )


class Contained:
    def __init__(self, handle: int, pid: int) -> None:
        self.handle, self.pid = handle, pid

    def wait(self, seconds: float) -> int | None:
        if _kernel32.WaitForSingleObject(self.handle, int(seconds * 1000)) != 0:
            return None
        code = wintypes.DWORD()
        _kernel32.GetExitCodeProcess(self.handle, ctypes.byref(code))
        return int(code.value)

    def close(self) -> None:
        _kernel32.CloseHandle(self.handle)


def launch(
    container: AppContainer, group: ProcessGroup, command: list[str], environment: dict[str, str], workdir: Path,
    stdout_handle: int | None = None,
) -> Contained:
    capabilities = _SecurityCapabilities(container.sid, None, 0, 0)
    size = ctypes.c_size_t()
    _kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
    buffer = ctypes.create_string_buffer(size.value)
    if not _kernel32.InitializeProcThreadAttributeList(buffer, 1, 0, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not _kernel32.UpdateProcThreadAttribute(
        buffer, 0, _ATTRIBUTE_SECURITY_CAPABILITIES, ctypes.byref(capabilities), ctypes.sizeof(capabilities), None,
        None,
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    startup = _StartupInfoEx()
    startup.startup.cb = ctypes.sizeof(startup)
    startup.attributes = ctypes.cast(buffer, ctypes.c_void_p)
    inherit = False
    if stdout_handle is not None:
        _kernel32.SetHandleInformation(stdout_handle, 1, 1)
        startup.startup.flags = _STARTF_USESTDHANDLES
        startup.startup.stdout = startup.startup.stderr = stdout_handle
        inherit = True
    info = _ProcessInformation()
    block = ctypes.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in sorted(environment.items())) + "\0")
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
    flags = (_EXTENDED_STARTUPINFO_PRESENT | _CREATE_SUSPENDED | _CREATE_NO_WINDOW | _CREATE_UNICODE_ENVIRONMENT)
    if not _kernel32.CreateProcessW(
        command[0], line, None, None, inherit, flags, block, str(workdir), ctypes.byref(startup), ctypes.byref(info)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not group._kernel32.AssignProcessToJobObject(group._handle, info.process):
            _kernel32.TerminateProcess(info.process, 1)
            raise OSError("job assignment failed")
        psutil.Process(info.pid).resume()
    finally:
        _kernel32.CloseHandle(info.thread)
    return Contained(info.process, int(info.pid))


def pipes() -> set[str]:
    import os

    return set(os.listdir("\\\\.\\pipe\\"))  # noqa: PTH208


def wait_until(predicate, seconds: float) -> bool:  # type: ignore[no-untyped-def]
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.1)
    return False
