"""Starts LibreOffice with a restricted copy of the user's token (ADR 0005). Windows only.

What the engine gets:
- no privileges beyond walking folders, and a second access check: it reaches a file only if the user may AND one of
  Users, Everyone, Restricted, the logon session or this launch's own identifier is also granted it. Folders that name
  only the user (the profile, Documents, other applications' data) are therefore out of reach;
- one folder granted to an identifier made for this launch, so engines cannot reach each other's folders;
- a desktop of its own, so it cannot send input to the user's windows, and job limits on clipboard, window handles
  and system settings;
- a job object with memory and process-count limits. soffice.bin is started directly with a limit of one process, so
  it cannot create a child process itself.

What it does NOT stop: reading files that Users or Everyone may read (including many folders on a second drive);
network access (the firewall rules do that); asking another program of the logon session to act, for example through
COM, WMI or the task scheduler (not yet tested); opening shared objects that the logon session may open; kernel flaws.
This narrows what a hostile document can reach. It is not a complete sandbox.
"""

import contextlib
import ctypes
import os
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path
from typing import TYPE_CHECKING, Any

from engine.netguard import system_directory

if TYPE_CHECKING:
    # Imported when used: the desktop package is not on the path of backend-only tools.
    from ioai_launcher.process_group import ProcessGroup

_TOKEN_ACCESS = 0x0001 | 0x0002 | 0x0008 | 0x0080 | 0x0100  # assign, duplicate, query, adjust default and session
_DISABLE_MAX_PRIVILEGE = 0x1
_TOKEN_USER, _TOKEN_DEFAULT_DACL, _TOKEN_LOGON_SID = 1, 6, 28
_CREATE_SUSPENDED = 0x00000004
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_CREATE_NO_WINDOW = 0x08000000
_FILE_OBJECT, _DACL = 1, 0x00000004
_PROTECTED_DACL, _UNPROTECTED_DACL, _SE_DACL_PROTECTED = 0x80000000, 0x20000000, 0x1000
_GRANT, _REVOKE, _INHERIT_ALL, _NO_INHERIT = 1, 4, 3, 0
_MODIFY = 0x001301BF
# LibreOffice lists the folder that holds its profile before it starts (measured 2026-12-09: with the profile folder
# alone granted it stops with "An internal error occurred"; list, traverse and read-attributes on the parent is enough).
_FOLDER_LISTING = 0x00000001 | 0x00000020 | 0x00000080 | 0x00100000 | 0x00020000  # list, traverse, attrs, sync, acl
# One identifier of this product, the same on every launch, so the one entry it holds can be found. No account holds
# it, so it grants nothing to any person or other program; only the visible editor's token carries it.
PRODUCT_EDITOR_SID = "S-1-5-21-1841375924-2630484113-1119386542-31337"
# LibreOffice ends with this on a new profile and expects to be started again.
RESTART_EXIT_CODE = 81
MAX_RESTARTS = 2
ENGINE_EXIT_SECONDS = 15.0
RESTART_WATCH_SECONDS = 20.0
# Users, Everyone, Restricted: what Windows and the program files need in order to load at all.
_BASE_RESTRICTING = ("S-1-5-32-545", "S-1-1-0", "S-1-5-12")


class IsolationError(OSError):
    pass


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]


_STARTF_USESHOWWINDOW, _SW_HIDE = 0x1, 0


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


def _libraries() -> tuple[Any, Any]:
    if sys.platform != "win32":
        raise IsolationError("restricted tokens exist on Windows only")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    handle, dword, pointer = wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)
    kernel32.GetCurrentProcess.restype = handle
    kernel32.CloseHandle.argtypes = [handle]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.WaitForSingleObject.argtypes = [handle, dword]
    kernel32.GetExitCodeProcess.argtypes = [handle, ctypes.POINTER(dword)]
    kernel32.TerminateProcess.argtypes = [handle, wintypes.UINT]
    kernel32.ResumeThread.argtypes = [handle]
    advapi32.OpenProcessToken.argtypes = [handle, dword, ctypes.POINTER(handle)]
    advapi32.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, pointer]
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi32.GetTokenInformation.argtypes = [handle, ctypes.c_int, ctypes.c_void_p, dword, ctypes.POINTER(dword)]
    advapi32.SetTokenInformation.argtypes = [handle, ctypes.c_int, ctypes.c_void_p, dword]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, dword, pointer, ctypes.c_void_p
    ]
    advapi32.GetSecurityDescriptorDacl.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), pointer, ctypes.POINTER(wintypes.BOOL)
    ]
    advapi32.CreateRestrictedToken.argtypes = [
        handle, dword, dword, ctypes.c_void_p, dword, ctypes.c_void_p, dword, ctypes.c_void_p, ctypes.POINTER(handle)
    ]
    advapi32.CreateProcessAsUserW.argtypes = [
        handle, wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, dword,
        ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(_StartupInfo), ctypes.POINTER(_ProcessInformation),
    ]
    return kernel32, advapi32


def _check(ok: object) -> None:
    if not ok:
        raise IsolationError(f"Windows error {ctypes.get_last_error() if sys.platform == 'win32' else 0}")


def _token_sid(kernel32: Any, advapi32: Any, token: Any, information: int, offset: int) -> str:
    size = wintypes.DWORD()
    advapi32.GetTokenInformation(token, information, None, 0, ctypes.byref(size))
    buffer = ctypes.create_string_buffer(size.value)
    _check(advapi32.GetTokenInformation(token, information, buffer, size.value, ctypes.byref(size)))
    entry = _SidAndAttributes.from_address(ctypes.addressof(buffer) + offset)
    text = wintypes.LPWSTR()
    _check(advapi32.ConvertSidToStringSidW(entry.sid, ctypes.byref(text)))
    try:
        return str(text.value)
    finally:
        kernel32.LocalFree(text)


def launch_identifier() -> str:
    """A security identifier nothing else on the computer holds, for one launch."""
    return "S-1-5-21-" + "-".join(str(secrets.randbits(32)) for _ in range(3)) + "-" + str(1000 + secrets.randbits(30))


class _Trustee(ctypes.Structure):
    _fields_ = [
        ("multiple", ctypes.c_void_p), ("operation", ctypes.c_int), ("form", ctypes.c_int), ("kind", ctypes.c_int),
        ("sid", ctypes.c_void_p),
    ]


class _ExplicitAccess(ctypes.Structure):
    _fields_ = [("rights", wintypes.DWORD), ("mode", ctypes.c_int), ("inheritance", wintypes.DWORD),
                ("trustee", _Trustee)]


def _add_access(
    folder: Path, identifier: str, rights: int = _MODIFY, inheritance: int = _INHERIT_ALL, mode: int = _GRANT,
) -> None:
    """Adds (or, with `_REVOKE`, removes) one entry. Other entries and inheritance stay as they are.

    The default is an inheritable "modify" entry."""
    kernel32, advapi32 = _libraries()
    pointer = ctypes.POINTER(ctypes.c_void_p)
    advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, pointer, pointer, pointer, pointer, pointer
    ]
    advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.SetEntriesInAclW.argtypes = [wintypes.ULONG, ctypes.c_void_p, ctypes.c_void_p, pointer]
    advapi32.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)
    ]
    sid, dacl, descriptor, merged = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    _check(advapi32.ConvertStringSidToSidW(identifier, ctypes.byref(sid)))
    try:
        if advapi32.GetNamedSecurityInfoW(
            str(folder), _FILE_OBJECT, _DACL, None, None, ctypes.byref(dacl), None, ctypes.byref(descriptor)
        ) or not dacl:
            raise IsolationError("the folder permission could not be read")
        entry = _ExplicitAccess(rights, mode, inheritance, _Trustee(None, 0, 0, 0, sid))
        if advapi32.SetEntriesInAclW(1, ctypes.byref(entry), dacl, ctypes.byref(merged)):
            raise IsolationError("the folder permission could not be built")
        control, revision = wintypes.WORD(), wintypes.DWORD()
        _check(advapi32.GetSecurityDescriptorControl(descriptor, ctypes.byref(control), ctypes.byref(revision)))
        # A private folder blocks inherited entries; say so again, or writing the list would let them back in.
        keep = _PROTECTED_DACL if control.value & _SE_DACL_PROTECTED else _UNPROTECTED_DACL
        name = ctypes.create_unicode_buffer(str(folder))
        if advapi32.SetNamedSecurityInfoW(name, _FILE_OBJECT, _DACL | keep, None, None, merged, None):
            raise IsolationError("the folder permission could not be changed")
    finally:
        for allocated in (sid, descriptor, merged):
            if allocated:
                kernel32.LocalFree(allocated)


def grant(folder: Path) -> str:
    """Opens one new, private folder of this application to one new identifier, which is returned.

    Call it before the engine starts. The entry is not removed afterwards: rewriting permissions over a tree the
    engine could write to would let links in it redirect the change, and the identifier is never used again. The
    folder is deleted with the job.
    """
    if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
        raise IsolationError("not a folder of this application")
    identifier = launch_identifier()
    _add_access(folder, identifier)
    return identifier


def _restricted_token(kernel32: Any, advapi32: Any, identifier: str, extra: Sequence[str] = ()) -> Any:
    base, token = wintypes.HANDLE(), wintypes.HANDLE()
    _check(advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_ACCESS, ctypes.byref(base)))
    sids: list[ctypes.c_void_p] = []
    try:
        # TOKEN_GROUPS starts with a count, aligned to a pointer; TOKEN_USER starts with the entry itself.
        logon = _token_sid(kernel32, advapi32, base, _TOKEN_LOGON_SID, ctypes.sizeof(ctypes.c_void_p))
        user = _token_sid(kernel32, advapi32, base, _TOKEN_USER, 0)
        for text in (*_BASE_RESTRICTING, logon, identifier, *extra):
            sid = ctypes.c_void_p()
            _check(advapi32.ConvertStringSidToSidW(text, ctypes.byref(sid)))
            sids.append(sid)
        entries = (_SidAndAttributes * len(sids))(*(_SidAndAttributes(sid, 0) for sid in sids))
        # Windows needs no privilege to start a process with a restricted version of the caller's own token.
        _check(advapi32.CreateRestrictedToken(
            base, _DISABLE_MAX_PRIVILEGE, 0, None, 0, None, len(sids), entries, ctypes.byref(token)
        ))
        # The process's own objects are checked twice too. Without this even cmd.exe fails to start (0xC0000142).
        descriptor = ctypes.c_void_p()
        sddl = f"D:(A;;GA;;;{logon})(A;;GA;;;{user})(A;;GA;;;SY)"
        _check(advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None))
        try:
            present, defaulted, acl = wintypes.BOOL(), wintypes.BOOL(), ctypes.c_void_p()
            _check(advapi32.GetSecurityDescriptorDacl(
                descriptor, ctypes.byref(present), ctypes.byref(acl), ctypes.byref(defaulted)
            ))
            _check(advapi32.SetTokenInformation(token, _TOKEN_DEFAULT_DACL, ctypes.byref(acl), ctypes.sizeof(acl)))
        finally:
            kernel32.LocalFree(descriptor)
        return token
    except BaseException:
        if token:
            kernel32.CloseHandle(token)
        raise
    finally:
        for sid in sids:
            kernel32.LocalFree(sid)
        kernel32.CloseHandle(base)


class RestrictedProcess:
    def __init__(self, kernel32: Any, handle: Any, pid: int) -> None:
        self._kernel32, self._handle, self.pid = kernel32, handle, pid
        self._code: int | None = None

    def poll(self) -> int | None:
        if self._handle is not None and self._kernel32.WaitForSingleObject(self._handle, 0) == 0:
            code = wintypes.DWORD()
            _check(self._kernel32.GetExitCodeProcess(self._handle, ctypes.byref(code)))
            self._code = int(code.value)
            self.close()
        return self._code

    def wait(self, seconds: float) -> int | None:
        if self._handle is not None:
            self._kernel32.WaitForSingleObject(self._handle, int(seconds * 1000))
        return self.poll()

    def terminate(self) -> None:
        """Ends exactly this process (the handle this application holds), which cannot have children (job limit)."""
        if self._handle is not None:
            self._kernel32.TerminateProcess(self._handle, 1)

    def close(self) -> None:
        """Releases the handle. It does not end the process: closing its job does that."""
        if self._handle is not None:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None


def spawn(
    group: ProcessGroup, command: Sequence[str], environment: Mapping[str, str], cwd: Path, identifier: str,
    desktop: str | None = None, visible: bool = False, extra: Sequence[str] = (), hidden: bool = False,
    before_resume: Callable[[Any], None] | None = None,
) -> RestrictedProcess:
    """`command[0]` is the program's full path. Nothing is inherited; the process joins `group` before it runs.
    `before_resume` is called with the process handle while the process is still suspended."""
    if isinstance(command, str | bytes) or not Path(command[0]).is_absolute():
        raise ValueError("an argument list starting with an absolute program path")
    kernel32, advapi32 = _libraries()
    # An elevated program's restricted token would keep high integrity and administrator membership.
    if sys.platform == "win32" and ctypes.windll.shell32.IsUserAnAdmin():
        raise IsolationError("the application is running as administrator")
    token = _restricted_token(kernel32, advapi32, identifier, extra)
    startup, info = _StartupInfo(), _ProcessInformation()
    startup.cb = ctypes.sizeof(startup)
    startup.desktop = desktop
    if hidden:
        # The first window of the process is created hidden, so an embedded editor never shows as a stand-alone window.
        startup.flags, startup.show = _STARTF_USESHOWWINDOW, _SW_HIDE
    block = ctypes.create_unicode_buffer(
        "".join(f"{name}={value}\0" for name, value in sorted(environment.items(), key=lambda i: i[0].upper())) + "\0"
    )
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(list(command)))
    try:
        _check(advapi32.CreateProcessAsUserW(
            token, command[0], line, None, None, False,
            _CREATE_SUSPENDED | _CREATE_UNICODE_ENVIRONMENT | (0 if visible else _CREATE_NO_WINDOW), block, str(cwd),
            ctypes.byref(startup), ctypes.byref(info),
        ))
    finally:
        kernel32.CloseHandle(token)
    try:
        group.assign(info.process)
        if before_resume is not None:
            before_resume(info.process)
        _check(kernel32.ResumeThread(info.thread) != 0xFFFFFFFF)
    except BaseException:
        kernel32.TerminateProcess(info.process, 1)
        kernel32.CloseHandle(info.process)
        raise
    finally:
        kernel32.CloseHandle(info.thread)
    return RestrictedProcess(kernel32, info.process, int(info.pid))


class EngineProcess:
    """A restricted soffice.bin that is started again when it asks for it. `poll` must be called while waiting."""

    def __init__(
        self, group: ProcessGroup, command: Sequence[str], environment: Mapping[str, str], cwd: Path, identifier: str,
        desktop: str | None = None,
    ) -> None:
        self._arguments = (group, command, environment, cwd, identifier, desktop)
        self._restarts = 2
        self._process = spawn(*self._arguments)

    @property
    def pid(self) -> int:
        return self._process.pid

    def poll(self) -> int | None:
        code = self._process.poll()
        if code == RESTART_EXIT_CODE and self._restarts:
            self._restarts -= 1
            self._process.close()
            self._process = spawn(*self._arguments)
            return None
        return code

    def wait(self, seconds: float) -> int | None:
        return self._process.wait(seconds)

    def close(self) -> None:
        self._process.close()


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("descriptor", ctypes.c_void_p), ("inherit", wintypes.BOOL)]


@contextmanager
def private_desktop(identifier: str) -> Generator[str]:
    """A desktop the user never sees. A program on it cannot send input to, or hook, the user's windows."""
    kernel32, advapi32 = _libraries()
    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    user32.CreateDesktopW.restype = wintypes.HANDLE
    user32.CreateDesktopW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p
    ]
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    token = wintypes.HANDLE()
    _check(advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_ACCESS, ctypes.byref(token)))
    try:
        logon = _token_sid(kernel32, advapi32, token, _TOKEN_LOGON_SID, ctypes.sizeof(ctypes.c_void_p))
        user = _token_sid(kernel32, advapi32, token, _TOKEN_USER, 0)
    finally:
        kernel32.CloseHandle(token)
    descriptor = ctypes.c_void_p()
    sddl = f"D:(A;;GA;;;{user})(A;;GA;;;{logon})(A;;GA;;;{identifier})(A;;GA;;;SY)"
    _check(advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None))
    name = "ioai-" + secrets.token_hex(8)
    try:
        attributes = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), descriptor, False)
        desktop = user32.CreateDesktopW(name, None, None, 0, 0x10000000, ctypes.byref(attributes))
        _check(desktop)
    finally:
        kernel32.LocalFree(descriptor)
    try:
        yield name
    finally:
        user32.CloseDesktop(desktop)


@contextmanager
def supervised_engine(
    program: Path, arguments: Sequence[str], workdir: Path, memory_limit_bytes: int,
) -> Generator[EngineProcess]:
    """soffice.bin from `program`, restricted to `workdir`, for as long as the block runs. Ended on leaving it."""
    from ioai_launcher.process_group import ProcessGroup

    command = [str(program / "soffice.bin"), *arguments]
    done = threading.Event()
    identifier = grant(workdir)
    with private_desktop(identifier) as desktop, ProcessGroup(
        memory_limit_bytes=memory_limit_bytes, process_limit=1, restrict_ui=True
    ) as group:
        engine = EngineProcess(group, command, engine_environment(program, workdir), workdir, identifier, desktop)

        def watch() -> None:
            # Starts it again when it asks to be (a new profile).
            while not done.wait(0.1):
                with contextlib.suppress(OSError):
                    engine.poll()

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            yield engine
        finally:
            done.set()
            watcher.join(timeout=10)
            # The worker has asked LibreOffice to terminate. Let it finish writing its profile before the job is
            # closed: ending it in the middle of a rewrite leaves files half replaced (measured: an unreadable
            # registrymodifications.xcu, a flaky TEST-TPL-03). Ended by the job afterwards if it does not.
            with contextlib.suppress(OSError):
                engine.wait(ENGINE_EXIT_SECONDS)
            engine.close()


class VisibleEditor:
    """A restricted LibreOffice window on the user's own desktop. See `start_visible_editor`.

    LibreOffice ends its first start on a new profile with exit code 81 and expects to be started again (measured
    2026-12-09, also on a seeded profile). A short watcher does that, with the same token rules, at most twice.
    """

    def __init__(self, process: RestrictedProcess, identifier: str, start: Callable[[], RestrictedProcess]) -> None:
        self.process, self.identifier = process, identifier
        self._start, self._restarts = start, MAX_RESTARTS
        self._lock = threading.Lock()
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self) -> None:
        deadline = time.monotonic() + RESTART_WATCH_SECONDS
        while time.monotonic() < deadline:
            with self._lock:
                code = self.process.poll()
                if code is not None and code != RESTART_EXIT_CODE:
                    return
                if code == RESTART_EXIT_CODE:
                    if not self._restarts:
                        return
                    self._restarts -= 1
                    self.process.close()
                    try:
                        self.process = self._start()
                    except (OSError, IsolationError):
                        return
                    deadline = time.monotonic() + RESTART_WATCH_SECONDS
            time.sleep(0.1)

    @property
    def pid(self) -> int:
        return self.process.pid

    def terminate(self) -> None:
        """The last resort for an embedded editor that does not end when asked. Not restarted afterwards."""
        with self._lock:
            self._restarts = 0
            self.process.terminate()

    def poll(self) -> int | None:
        with self._lock:
            code = self.process.poll()
            # While a restart is still possible the first exit is not the end of the editor.
            return None if code == RESTART_EXIT_CODE and self._restarts else code


def start_visible_editor(
    program: Path, arguments: Sequence[str], profile: Path, working: Path, memory_limit_bytes: int,
    executable: str = "soffice.bin", process_limit: int = 1, hidden: bool = False,
    before_resume: Callable[[Any], None] | None = None, extra_environment: Mapping[str, str] | None = None,
) -> VisibleEditor:
    """soffice.bin with a window, restricted to the profile folder and the one working-copy folder (ADR 0005, D3).

    Differences from the invisible engine, each deliberate: it is on the user's desktop (a person must use it), its job
    has no UI restrictions (the clipboard is needed to edit), and the job does not kill it when this application
    exits (closing the application must not discard unsaved work). What stays: the restricted token with one
    identifier granted on exactly two folders, no inherited environment, no child process (limit of one), and the
    memory limit. It cannot read the original document, the manifest of the session, or other sessions' folders.
    """
    from ioai_launcher.process_group import ProcessGroup

    for folder in (profile, working):
        if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
            raise IsolationError("not a folder of this application")
    parent = profile.parent
    if parent.is_symlink() or parent.is_junction() or not parent.is_dir():
        raise IsolationError("not a folder of this application")
    identifier = launch_identifier()
    # The parent may be listed, not entered: the entry is not inherited, so the other profiles stay closed.
    _add_access(parent, PRODUCT_EDITOR_SID, _FOLDER_LISTING, _NO_INHERIT)
    _add_access(profile, identifier)
    _add_access(working, identifier)
    # The file dialogs of the editor (Save As, Export) list the folder that holds the working folder, which is the
    # session folder. Names only: its manifest stays unreadable and nothing in it can be written.
    _add_access(working.parent, PRODUCT_EDITOR_SID, _FOLDER_LISTING, _NO_INHERIT)
    command = [str(program / executable), *arguments]
    environment = {**engine_environment(program, profile), **(extra_environment or {})}

    def start() -> RestrictedProcess:
        group = ProcessGroup(memory_limit_bytes=memory_limit_bytes, process_limit=process_limit, keep_running=True)
        try:
            return spawn(
                group, command, environment, profile, identifier, None, visible=True, extra=(PRODUCT_EDITOR_SID,),
                hidden=hidden, before_resume=before_resume,
            )
        finally:
            group.close()  # only releases the handle: the editor keeps running inside its job

    return VisibleEditor(start(), identifier, start)


def engine_environment(program: Path, temporary: Path) -> dict[str, str]:
    system = system_directory()
    keep = ("SYSTEMDRIVE", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "COMPUTERNAME")
    environment = {name: os.environ[name] for name in keep if name in os.environ}
    environment.update({
        "SYSTEMROOT": system, "WINDIR": system, "PATH": os.pathsep.join((str(program), str(Path(system) / "System32"))),
        "TEMP": str(temporary), "TMP": str(temporary),
    })
    return environment
