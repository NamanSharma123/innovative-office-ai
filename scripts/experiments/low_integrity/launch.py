"""EXPERIMENT ONLY (ADR 0002). Not product code, never packaged, not a sandbox.

Starts a process suspended, optionally with a low-integrity copy of the current token, places it in a job
object, then resumes it. `integrity="medium"` is the control: the same launch without lowering.
"""

import ctypes
import msvcrt
import subprocess
from ctypes import wintypes
from pathlib import Path
from typing import IO

import psutil

from ioai_launcher.process_group import ProcessGroup

_LOW_SID = "S-1-16-4096"
_TOKEN_ACCESS = 0x0001 | 0x0002 | 0x0008 | 0x0080 | 0x0100  # assign, duplicate, query, adjust default/session
_TOKEN_INTEGRITY_LEVEL = 25
_SE_GROUP_INTEGRITY = 0x20
_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_STARTF_USESTDHANDLES = 0x00000100


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
        ("title", wintypes.LPWSTR), ("x", wintypes.DWORD), ("y", wintypes.DWORD), ("x_size", wintypes.DWORD),
        ("y_size", wintypes.DWORD), ("x_chars", wintypes.DWORD), ("y_chars", wintypes.DWORD),
        ("fill", wintypes.DWORD), ("flags", wintypes.DWORD), ("show", wintypes.WORD),
        ("reserved_size", wintypes.WORD), ("reserved_bytes", ctypes.c_void_p), ("stdin", wintypes.HANDLE),
        ("stdout", wintypes.HANDLE), ("stderr", wintypes.HANDLE),
    ]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("process", wintypes.HANDLE), ("thread", wintypes.HANDLE),
        ("pid", wintypes.DWORD), ("tid", wintypes.DWORD),
    ]


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
_advapi32.DuplicateTokenEx.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(wintypes.HANDLE)
]
_advapi32.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
_advapi32.GetLengthSid.argtypes = [ctypes.c_void_p]
_advapi32.SetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p
]
_advapi32.GetSecurityDescriptorDacl.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)
]
_advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
_advapi32.CreateRestrictedToken.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ctypes.c_void_p, ctypes.POINTER(wintypes.HANDLE),
]
_advapi32.GetTokenInformation.argtypes = [
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
]
_advapi32.CreateProcessAsUserW.argtypes = [
    wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
    wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(_StartupInfo),
    ctypes.POINTER(_ProcessInformation),
]


_DISABLE_MAX_PRIVILEGE = 0x1
_TOKEN_LOGON_SID = 28
_SE_GROUP_LOGON_ID = 0xC0000000
# Restricting SIDs: an access check must succeed for the user's own groups AND for one of these. Files whose access
# lists name only the user (the profile, Documents) are therefore unreachable; Program Files (Users) stays readable.
_RESTRICT = ("S-1-5-32-545", "S-1-1-0", "S-1-5-12")


def logon_sid_text() -> str:
    """The SID of this logon session. Granting it on a folder lets a restricted process (and only those) use it."""
    token = wintypes.HANDLE()
    _check(_advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), _TOKEN_ACCESS, ctypes.byref(token)))
    try:
        size = wintypes.DWORD()
        _advapi32.GetTokenInformation(token, _TOKEN_LOGON_SID, None, 0, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        _check(_advapi32.GetTokenInformation(token, _TOKEN_LOGON_SID, buffer, size.value, ctypes.byref(size)))
        count = ctypes.cast(buffer, ctypes.POINTER(wintypes.DWORD))[0]
        assert count >= 1
        entry = ctypes.cast(ctypes.addressof(buffer) + ctypes.sizeof(ctypes.c_void_p), ctypes.POINTER(_SidAndAttributes))[0]
        text = wintypes.LPWSTR()
        _check(_advapi32.ConvertSidToStringSidW(entry.sid, ctypes.byref(text)))
        return text.value or ""
    finally:
        _kernel32.CloseHandle(token)


def user_sid_text() -> str:
    token = wintypes.HANDLE()
    _check(_advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), _TOKEN_ACCESS, ctypes.byref(token)))
    try:
        size = wintypes.DWORD()
        _advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        _check(_advapi32.GetTokenInformation(token, 1, buffer, size.value, ctypes.byref(size)))
        entry = ctypes.cast(buffer, ctypes.POINTER(_SidAndAttributes))[0]
        text = wintypes.LPWSTR()
        _check(_advapi32.ConvertSidToStringSidW(entry.sid, ctypes.byref(text)))
        return text.value or ""
    finally:
        _kernel32.CloseHandle(token)


def _set_default_dacl(token: wintypes.HANDLE) -> None:
    """The process must be able to open its own process and token objects, which are checked against this list
    twice under a restricted token. Without it even cmd.exe fails to start (0xC0000142)."""
    sddl = f"D:(A;;GA;;;{logon_sid_text()})(A;;GA;;;{user_sid_text()})(A;;GA;;;SY)"
    descriptor = ctypes.c_void_p()
    _check(_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None))
    present, defaulted, acl = wintypes.BOOL(), wintypes.BOOL(), ctypes.c_void_p()
    _check(_advapi32.GetSecurityDescriptorDacl(descriptor, ctypes.byref(present), ctypes.byref(acl), ctypes.byref(defaulted)))
    holder = ctypes.c_void_p(acl.value)
    _check(_advapi32.SetTokenInformation(token, 6, ctypes.byref(holder), ctypes.sizeof(holder)))


def _restricted(base: wintypes.HANDLE) -> wintypes.HANDLE:
    sids, entries = [], []
    for text in (*_RESTRICT, logon_sid_text()):
        sid = ctypes.c_void_p()
        _check(_advapi32.ConvertStringSidToSidW(text, ctypes.byref(sid)))
        sids.append(sid)
        entries.append(_SidAndAttributes(sid, 0))
    array = (_SidAndAttributes * len(entries))(*entries)
    new = wintypes.HANDLE()
    _check(_advapi32.CreateRestrictedToken(
        base, _DISABLE_MAX_PRIVILEGE, 0, None, 0, None, len(entries), array, ctypes.byref(new)
    ))
    _set_default_dacl(new)
    return new


def _check(ok: object) -> None:
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def _token(integrity: str) -> wintypes.HANDLE:
    current, copy = wintypes.HANDLE(), wintypes.HANDLE()
    _check(_advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), _TOKEN_ACCESS, ctypes.byref(current)))
    if integrity == "restricted":
        # Windows waives the assign-token privilege only for a restricted version of the caller's OWN primary token.
        try:
            return _restricted(current)
        finally:
            _kernel32.CloseHandle(current)
    try:
        # SecurityImpersonation, TokenPrimary
        _check(_advapi32.DuplicateTokenEx(current, _TOKEN_ACCESS, None, 2, 1, ctypes.byref(copy)))
    finally:
        _kernel32.CloseHandle(current)
    if integrity == "restricted":
        restricted = _restricted(copy)
        _kernel32.CloseHandle(copy)
        return restricted
    if integrity == "low":
        sid = ctypes.c_void_p()
        _check(_advapi32.ConvertStringSidToSidW(_LOW_SID, ctypes.byref(sid)))
        label = _SidAndAttributes(sid, _SE_GROUP_INTEGRITY)
        size = ctypes.sizeof(label) + _advapi32.GetLengthSid(sid)
        _check(_advapi32.SetTokenInformation(copy, _TOKEN_INTEGRITY_LEVEL, ctypes.byref(label), size))
    return copy


def label_low(folder: Path) -> None:
    """Lets a low-integrity process write here. Only ever applied to folders this experiment created."""
    subprocess.run(  # noqa: S603 - fixed program, our own new folder
        ["icacls.exe", str(folder), "/setintegritylevel", "(OI)(CI)L"], check=True, capture_output=True  # noqa: S607
    )


class Launched:
    def __init__(self, handle: int, pid: int) -> None:
        self._handle, self.pid = handle, pid

    def wait(self, seconds: float) -> int | None:
        """The exit code, or None if it is still running."""
        if _kernel32.WaitForSingleObject(self._handle, int(seconds * 1000)) != 0:
            return None
        code = wintypes.DWORD()
        _check(_kernel32.GetExitCodeProcess(self._handle, ctypes.byref(code)))
        return int(code.value)

    def close(self) -> None:
        _kernel32.CloseHandle(self._handle)


def launch(
    group: ProcessGroup, integrity: str, command: list[str], environment: dict[str, str], workdir: Path,
    stdin: IO[bytes], stdout: IO[bytes],
) -> Launched:
    if integrity not in ("low", "medium", "restricted"):
        raise ValueError(integrity)
    token = _token(integrity)
    startup, info = _StartupInfo(), _ProcessInformation()
    startup.cb = ctypes.sizeof(startup)
    startup.flags = _STARTF_USESTDHANDLES
    handles = [msvcrt.get_osfhandle(stream.fileno()) for stream in (stdin, stdout)]
    for handle in handles:
        _check(_kernel32.SetHandleInformation(wintypes.HANDLE(handle), 1, 1))
    startup.stdin, startup.stdout, startup.stderr = handles[0], handles[1], handles[1]
    block = ctypes.create_unicode_buffer(
        "".join(f"{key}={value}\0" for key, value in sorted(environment.items())) + "\0"
    )
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
    try:
        _check(_advapi32.CreateProcessAsUserW(
            token, command[0], line, None, None, True,
            _CREATE_SUSPENDED | _CREATE_NO_WINDOW | _CREATE_UNICODE_ENVIRONMENT, block, str(workdir),
            ctypes.byref(startup), ctypes.byref(info),
        ))
    finally:
        _kernel32.CloseHandle(token)
        for handle in handles:
            _kernel32.SetHandleInformation(wintypes.HANDLE(handle), 1, 0)
    try:
        # The job is assigned while the process is still suspended.
        if not group._kernel32.AssignProcessToJobObject(group._handle, info.process):
            _kernel32.TerminateProcess(wintypes.HANDLE(info.process), 1)
            raise OSError("the process could not be assigned to the job")
        psutil.Process(info.pid).resume()
    finally:
        _kernel32.CloseHandle(info.thread)
    return Launched(info.process, int(info.pid))
