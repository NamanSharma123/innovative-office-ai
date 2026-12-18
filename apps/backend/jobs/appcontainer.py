"""Starts a parser worker inside a Windows AppContainer (ADR 0006). Windows only.

What the worker gets:
- a package identity of its own for the length of one job, with write access to that job's folder only;
- read access to the program files, through one private capability that no other application holds;
- **no** network capability, so the system refuses its connections;
- a job object: memory, process count and processor time limits, no clipboard or desktop access, killed on close;
- for parsers that need none, a policy that refuses child processes;
- exactly two inherited handles: its request and its reply.

It is still the same user on the same kernel: this limits what a broken or hostile parser can reach. It is not a claim
of safety against a kernel or Windows broker vulnerability.
"""

import contextlib
import ctypes
import os
import subprocess
import sys
from collections.abc import Generator
from ctypes import wintypes
from pathlib import Path
from typing import IO, Any

# Grants of read access to the program files name this capability. Installers use CAPABILITY_SID.
CAPABILITY_NAME = "innovativeOfficeAI.parserRuntime"
PROFILE_PREFIX = "InnovativeOfficeAI.parser."
SLOTS = 8

_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_SUSPENDED = 0x00000004
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_CREATE_NO_WINDOW = 0x08000000
_DETACHED_PROCESS = 0x00000008
_STARTF_USESTDHANDLES = 0x00000100
_ATTRIBUTE_HANDLE_LIST = 0x00020002
_ATTRIBUTE_SECURITY_CAPABILITIES = 0x00020009
_ATTRIBUTE_CHILD_PROCESS_POLICY = 0x0002000E
_CHILD_PROCESS_RESTRICTED = 1
_SE_GROUP_ENABLED = 0x00000004


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]


class _SecurityCapabilities(ctypes.Structure):
    _fields_ = [
        ("sid", ctypes.c_void_p), ("capabilities", ctypes.POINTER(_SidAndAttributes)), ("count", wintypes.DWORD),
        ("reserved", wintypes.DWORD),
    ]


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR),
        ("title", wintypes.LPWSTR), ("x", wintypes.DWORD), ("y", wintypes.DWORD), ("x_size", wintypes.DWORD),
        ("y_size", wintypes.DWORD), ("x_chars", wintypes.DWORD), ("y_chars", wintypes.DWORD),
        ("fill", wintypes.DWORD), ("flags", wintypes.DWORD), ("show", wintypes.WORD),
        ("reserved_size", wintypes.WORD), ("reserved_bytes", ctypes.c_void_p), ("stdin", wintypes.HANDLE),
        ("stdout", wintypes.HANDLE), ("stderr", wintypes.HANDLE),
    ]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [("info", _StartupInfo), ("attributes", ctypes.c_void_p)]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("process", wintypes.HANDLE), ("thread", wintypes.HANDLE), ("pid", wintypes.DWORD), ("tid", wintypes.DWORD),
    ]


def _libraries() -> tuple[Any, Any, Any, Any]:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernelbase = ctypes.WinDLL("kernelbase", use_last_error=True)
    userenv.CreateAppContainerProfile.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    userenv.CreateAppContainerProfile.restype = ctypes.c_long
    userenv.DeleteAppContainerProfile.argtypes = [wintypes.LPCWSTR]
    userenv.DeleteAppContainerProfile.restype = ctypes.c_long
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi32.FreeSid.argtypes = [ctypes.c_void_p]
    kernelbase.DeriveCapabilitySidsFromName.argtypes = [
        wintypes.LPCWSTR, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)), ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)), ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel32.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD,
        ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(_StartupInfoEx), ctypes.POINTER(_ProcessInformation),
    ]
    return kernel32, userenv, advapi32, kernelbase


def _check(ok: object) -> None:
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def _sid_text(advapi32: Any, kernel32: Any, sid: ctypes.c_void_p) -> str:
    text = wintypes.LPWSTR()
    _check(advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)))
    try:
        return str(text.value)
    finally:
        kernel32.LocalFree(text)


def runtime_capability() -> tuple[ctypes.c_void_p, str]:
    """The capability SID for CAPABILITY_NAME. It is derived from the name, so it is the same on every computer.

    The SID memory is left allocated: it is used for the life of the process.
    """
    kernel32, _, advapi32, kernelbase = _libraries()
    groups = ctypes.POINTER(ctypes.c_void_p)()
    sids = ctypes.POINTER(ctypes.c_void_p)()
    group_count, count = wintypes.DWORD(), wintypes.DWORD()
    _check(kernelbase.DeriveCapabilitySidsFromName(
        CAPABILITY_NAME, ctypes.byref(groups), ctypes.byref(group_count), ctypes.byref(sids), ctypes.byref(count)
    ))
    sid = ctypes.c_void_p(sids[0])
    return sid, _sid_text(advapi32, kernel32, sid)


def grant(folder: Path, sid_text: str, rights: str) -> None:
    """Adds one inheritable entry for a container or capability SID on a folder this application owns."""
    system = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "icacls.exe"
    subprocess.run(  # noqa: S603 - fixed program; the folder and SID are this application's own
        [str(system), str(folder), "/grant", f"*{sid_text}:(OI)(CI){rights}"], check=True, capture_output=True,
        timeout=120, creationflags=_CREATE_NO_WINDOW,
    )


def revoke(folder: Path, sid_text: str) -> None:
    system = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "icacls.exe"
    subprocess.run(  # noqa: S603 - fixed program; the folder and SID are this application's own
        [str(system), str(folder), "/remove", f"*{sid_text}"], check=True, capture_output=True, timeout=120,
        creationflags=_CREATE_NO_WINDOW,
    )


class Container:
    """A package identity for one job. `sid_text` is what folders for this job are granted to."""

    def __init__(self, sid: ctypes.c_void_p, sid_text: str) -> None:
        self.sid, self.sid_text = sid, sid_text


@contextlib.contextmanager
def container() -> Generator[Container]:
    """Claims one of a few fixed names, creates its profile anew and deletes it afterwards.

    Fixed names cannot pile up if the application is killed; the next use deletes and recreates them. The named mutex
    keeps two jobs, in this process or another of the same user, from sharing an identity at the same time.
    """
    kernel32, userenv, advapi32, _ = _libraries()
    mutex = None
    slot = -1
    for slot in range(SLOTS):
        handle = kernel32.CreateMutexW(None, False, f"Local\\{PROFILE_PREFIX}{slot}")
        _check(handle)
        # 0: owned now. 0x80: abandoned by a process that died, owned now.
        if kernel32.WaitForSingleObject(handle, 0) in (0, 0x80):
            mutex = handle
            break
        kernel32.CloseHandle(handle)
    if mutex is None:
        raise OSError("no free worker container")
    name = f"{PROFILE_PREFIX}{slot}"
    sid = ctypes.c_void_p()
    try:
        userenv.DeleteAppContainerProfile(name)
        code = userenv.CreateAppContainerProfile(name, name, "Innovative Office AI parser", None, 0, ctypes.byref(sid))
        if code != 0:
            raise OSError(f"container profile 0x{code & 0xFFFFFFFF:08X}")
        yield Container(sid, _sid_text(advapi32, kernel32, sid))
    finally:
        userenv.DeleteAppContainerProfile(name)
        if sid:
            advapi32.FreeSid(sid)
        kernel32.ReleaseMutex(mutex)
        kernel32.CloseHandle(mutex)


class ContainedProcess:
    """The parts of `subprocess.Popen` that the worker supervisor uses."""

    def __init__(self, kernel32: Any, handle: Any, pid: int, stdin: IO[bytes], stdout: IO[bytes]) -> None:
        self._kernel32, self._handle, self.pid = kernel32, handle, pid
        self.stdin, self.stdout = stdin, stdout
        self.returncode: int | None = None

    def poll(self) -> int | None:
        running = self.returncode is None and self._handle is not None
        if running and self._kernel32.WaitForSingleObject(self._handle, 0) == 0:
            code = wintypes.DWORD()
            _check(self._kernel32.GetExitCodeProcess(self._handle, ctypes.byref(code)))
            self.returncode = int(code.value)
        return self.returncode

    def close(self) -> None:
        if self._handle is not None:
            self.poll()
            self._kernel32.CloseHandle(self._handle)
            self._handle = None


def spawn(
    identity: Container, job: Any, command: list[str], environment: dict[str, str], workdir: Path,
    *, no_children: bool,
) -> ContainedProcess:
    """Creates the process suspended inside the container, puts it in `job`, then lets it run. Fails closed."""
    if not supported():
        raise OSError("unsupported_platform")
    import msvcrt

    kernel32, _, _, _ = _libraries()
    capability, _ = runtime_capability()
    child_in, parent_out = os.pipe()
    parent_in, child_out = os.pipe()
    # Library warnings can quote the document and would corrupt the protocol, so error output goes nowhere.
    child_error = os.open(os.devnull, os.O_WRONLY)
    attributes = None
    info = _ProcessInformation()
    try:
        child_ends = (child_in, child_out, child_error)
        handles = (wintypes.HANDLE * 3)(*(msvcrt.get_osfhandle(fd) for fd in child_ends))
        for fd in child_ends:
            os.set_handle_inheritable(msvcrt.get_osfhandle(fd), True)
        size = ctypes.c_size_t()
        kernel32.InitializeProcThreadAttributeList(None, 3, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        _check(kernel32.InitializeProcThreadAttributeList(attributes, 3, 0, ctypes.byref(size)))
        granted = (_SidAndAttributes * 1)(_SidAndAttributes(capability, _SE_GROUP_ENABLED))
        security = _SecurityCapabilities(identity.sid, granted, 1, 0)
        policy = wintypes.DWORD(_CHILD_PROCESS_RESTRICTED)
        wanted: list[tuple[int, Any]] = [
            (_ATTRIBUTE_HANDLE_LIST, handles), (_ATTRIBUTE_SECURITY_CAPABILITIES, security),
        ]
        if no_children:
            wanted.append((_ATTRIBUTE_CHILD_PROCESS_POLICY, policy))
        for attribute, value in wanted:
            _check(kernel32.UpdateProcThreadAttribute(
                attributes, 0, attribute, ctypes.byref(value), ctypes.sizeof(value), None, None
            ))
        startup = _StartupInfoEx()
        startup.info.cb = ctypes.sizeof(startup)
        startup.info.flags = _STARTF_USESTDHANDLES
        startup.info.stdin, startup.info.stdout, startup.info.stderr = handles[0], handles[1], handles[2]
        startup.attributes = ctypes.cast(attributes, ctypes.c_void_p)
        block = ctypes.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in sorted(environment.items())) + "\0")
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        flags = _EXTENDED_STARTUPINFO_PRESENT | _CREATE_SUSPENDED | _CREATE_UNICODE_ENVIRONMENT
        # A hidden console is itself a process, so a worker that may not have children is detached instead.
        flags |= _DETACHED_PROCESS if no_children else _CREATE_NO_WINDOW
        _check(kernel32.CreateProcessW(
            command[0], line, None, None, True, flags, block, str(workdir), ctypes.byref(startup), ctypes.byref(info)
        ))
        try:
            job.assign(info.process)
            if kernel32.ResumeThread(info.thread) == 0xFFFFFFFF:
                raise ctypes.WinError(ctypes.get_last_error())
        except BaseException:
            kernel32.TerminateProcess(info.process, 1)
            kernel32.CloseHandle(info.process)
            raise
        finally:
            kernel32.CloseHandle(info.thread)
    except BaseException:
        for fd in (parent_out, parent_in):
            os.close(fd)
        raise
    finally:
        for fd in (child_in, child_out, child_error):
            os.close(fd)
        if attributes is not None:
            kernel32.DeleteProcThreadAttributeList(attributes)
    return ContainedProcess(
        kernel32, info.process, int(info.pid), os.fdopen(parent_out, "wb"), os.fdopen(parent_in, "rb")
    )


def supported() -> bool:
    return sys.platform == "win32"
