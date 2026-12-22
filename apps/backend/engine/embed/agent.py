"""The application's side of an embedded editor's channel (ADR 0009).

Two things, both set up for every process LibreOffice starts for the launch (it restarts itself once on a new profile):

1. The command channel: two anonymous pipes whose far ends are duplicated into the editor process before it runs. There
   is no UNO endpoint and no name another program could connect to.
2. The instance pipe is checked against the launched process and restricted with a Windows access list.
   The application monitors isolation throughout the session. Independent review remains open.
"""

from __future__ import annotations

import contextlib
import ctypes
import hashlib
import json
import logging
import os
import queue
import threading
import time
from collections import deque
from collections.abc import Sequence
from ctypes import wintypes
from pathlib import Path
from typing import Any

import psutil

from engine import editor_agent

logger = logging.getLogger("ioai.embed")

AGENT_SOURCE = Path(editor_agent.__file__).resolve().with_suffix(".py")
DEFAULT_TIMEOUT = 15.0
CONNECT_TIMEOUT = 60.0
# LibreOffice ends its first process on a new profile and starts again (exit code 81, also on a seeded profile).
# A document given to that first process would be lost, so the launch is ready only on the second one, or when the
# first has plainly stayed.
FIRST_PROCESS_SETTLE_SECONDS = 8.0
# A profile that was copied from the engine template has already been through that first start: measured on the
# installed engine (4 of 4 starts, then 16 of 16), the first process stays and there is no restart, so the full wait
# above was pure waiting (8.1 s per start against 2.4 s for a profile built from nothing). A shorter wait is enough
# there;
# should a restart ever come later, the document call fails and the start is reported as failed, never half done.
SEEDED_SETTLE_SECONDS = 2.0


def settle_seconds_for(seeded: bool) -> float:
    """How long the first editor process must stay before the launch counts as ready (see the two values above)."""
    return SEEDED_SETTLE_SECONDS if seeded else FIRST_PROCESS_SETTLE_SECONDS
MAX_REPLY_BYTES = 64 * 1024
# SYSTEM: everything. OWNER RIGHTS: read the list only, which removes the owner's implicit right to rewrite it.
_LOCKED_DACL = "D:P(A;;GA;;;SY)(A;;RC;;;OW)"


class AgentError(Exception):
    """A fixed error code from the agent or from the transport (`timeout`, `editor_ended`)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def instance_pipe_name(user_sid: str, profile: Path) -> str:
    digest = hashlib.md5(profile.as_uri().encode("utf-16-le"), usedforsecurity=False).digest()
    return f"OSL_PIPE_{user_sid}_SingleOfficeIPC_" + "".join(f"{byte:x}" for byte in digest)


def _current_user_sid() -> str:
    from engine import isolation

    kernel32, advapi32 = isolation._libraries()
    token = wintypes.HANDLE()
    isolation._check(advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)))
    try:
        return isolation._token_sid(kernel32, advapi32, token, isolation._TOKEN_USER, 0)
    finally:
        kernel32.CloseHandle(token)


class InstancePipeLock:
    """Locks every incarnation of one profile's instance pipe as it appears, until `close`."""

    def __init__(self, profile: Path) -> None:
        if os.name != "nt":
            raise AgentError("unsupported_platform")
        self.path = "\\\\.\\pipe\\" + instance_pipe_name(_current_user_sid(), profile)
        self.locked = threading.Event()
        self.failed = False
        self._guard = threading.Lock()
        self.pid = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="editor-pipe-lock")

    @property
    def active(self) -> bool:
        return not self.failed and self.locked.is_set() and self._thread.is_alive()

    def require_unused_name(self) -> None:
        """Called while each new process is suspended. Never talk to a pre-existing server."""
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
        kernel.WaitNamedPipeW.restype = wintypes.BOOL
        # A busy pipe, access denial or timeout is not evidence of absence.
        if kernel.WaitNamedPipeW(self.path, 1) or ctypes.get_last_error() != 2:  # ERROR_FILE_NOT_FOUND
            raise OSError("editor instance pipe unavailable")

    def expect(self, pid: int) -> None:
        with self._guard:
            self.locked.clear()
            self.pid = pid

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
            wintypes.HANDLE,
        ]
        kernel32.GetNamedPipeServerProcessId.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p
        ]
        advapi32.SetKernelObjectSecurity.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p]
        descriptor = ctypes.c_void_p()
        if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            _LOCKED_DACL, 1, ctypes.byref(descriptor), None
        ):
            self.failed = True
            return
        invalid = wintypes.HANDLE(-1).value
        read_write_and_dac, open_existing, anonymous_level = 0xC0000000 | 0x40000, 3, 0x00100000
        try:
            while not self._stop.is_set():
                if not self.pid:
                    self._stop.wait(0.001)
                    continue
                handle = kernel32.CreateFileW(
                    self.path, read_write_and_dac, 0, None, open_existing, anonymous_level, None
                )
                if handle != invalid:
                    try:
                        with self._guard:
                            server = wintypes.ULONG()
                            if not (
                                self.pid
                                and kernel32.GetNamedPipeServerProcessId(handle, ctypes.byref(server))
                                and server.value == self.pid
                                and advapi32.SetKernelObjectSecurity(handle, 0x4 | 0x80000000, descriptor)
                            ):
                                self.failed = True
                                logger.error("editor_pipe_lock_failed")
                                return
                            self.locked.set()
                    finally:
                        kernel32.CloseHandle(handle)
                self._stop.wait(0.005 if self.locked.is_set() else 0.001)
        finally:
            kernel32.LocalFree(descriptor)

    def close(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)


def listening_endpoints(pid: int) -> int:
    """How many sockets the editor process listens on. It must be none."""
    try:
        return sum(1 for c in psutil.Process(pid).net_connections(kind="tcp") if c.status == psutil.CONN_LISTEN)
    except (psutil.Error, OSError) as error:
        raise AgentError("editor_not_isolated") from error


class EditorAgent:
    """One editor's channel. `attach` is called for each process of the launch, before that process runs."""

    def __init__(self, profile: Path, working: Path, settle_seconds: float = FIRST_PROCESS_SETTLE_SECONDS) -> None:
        self._profile, self._working = profile, working
        self._settle_seconds = settle_seconds
        self._lock = threading.Lock()
        self._calls = threading.Lock()
        self._writer: int | None = None
        self._generation = 0
        self._attached_at = 0.0
        self._connected = threading.Event()
        self._replies: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=64)
        self._requests: deque[str] = deque(maxlen=8)
        self._counter = 0
        self.broken = False
        self.pipe_lock = InstancePipeLock(profile)
        self.pipe_lock.start()

    def attach(self, process_handle: Any) -> None:
        """Creates the two anonymous pipes and duplicates their far ends into the (still suspended) process."""
        import msvcrt

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetProcessId.argtypes = [wintypes.HANDLE]
        kernel32.GetProcessId.restype = wintypes.DWORD
        pid = kernel32.GetProcessId(process_handle)
        if not pid:
            raise OSError("the editor process could not be identified")
        kernel32.DuplicateHandle.argtypes = [
            wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD,
            wintypes.BOOL, wintypes.DWORD,
        ]
        self.pipe_lock.require_unused_name()
        child_read, ours_write = os.pipe()
        try:
            ours_read, child_write = os.pipe()
        except OSError:
            os.close(child_read)
            os.close(ours_write)
            raise
        values: list[int] = []
        try:
            for descriptor in (child_read, child_write):
                copied = wintypes.HANDLE()
                if not kernel32.DuplicateHandle(
                    kernel32.GetCurrentProcess(), msvcrt.get_osfhandle(descriptor),  # type: ignore[attr-defined,unused-ignore]
                    process_handle, ctypes.byref(copied), 0, False, 2,  # same access, not inheritable
                ):
                    raise OSError("the editor channel could not be created")
                values.append(int(copied.value or 0))
            # Handle numbers mean something only inside that process.
            (self._profile / editor_agent.CHANNEL_FILE).write_text(
                json.dumps({"read": values[0], "write": values[1], "working": str(self._working)}), encoding="utf-8"
            )
        except OSError:
            os.close(ours_write)
            os.close(ours_read)
            raise
        finally:
            os.close(child_read)
            os.close(child_write)
        with self._lock:
            if self.broken:
                os.close(ours_write)
                os.close(ours_read)
                raise OSError("editor channel already closed")
            previous, self._writer = self._writer, ours_write
            self.pipe_lock.expect(pid)
            self._attached_at = time.monotonic()
            self._generation += 1
            generation = self._generation
            self._connected.clear()
            self._requests.clear()
        if previous is not None:
            with contextlib.suppress(OSError):
                os.close(previous)
        threading.Thread(target=self._read, args=(ours_read, generation), daemon=True, name="editor-agent").start()

    def _read(self, descriptor: int, generation: int) -> None:
        with os.fdopen(descriptor, "rb") as stream:
            for raw in iter(lambda: stream.readline(MAX_REPLY_BYTES), b""):
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                with self._lock:
                    if self.broken or generation != self._generation:
                        return
                    if not isinstance(message, dict):
                        continue
                    event = message.get("event")
                    if event == "connected":
                        self._connected.set()
                    elif event == "request":
                        name = message.get("name")
                        if name in ("save", "save_as", "export_pdf", "close"):
                            self._requests.append(str(name))
                    elif event is None:
                        with contextlib.suppress(queue.Full):
                            self._replies.put_nowait(message)

    def wait_ready(self, alive: Any, timeout: float = CONNECT_TIMEOUT) -> None:
        """Until the agent answers and the instance pipe is locked. No document is created before both."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.pipe_lock.failed:
                raise AgentError("editor_not_isolated")
            settled = self._generation > 1 or time.monotonic() - self._attached_at >= self._settle_seconds
            if settled and self._connected.is_set() and self.pipe_lock.locked.is_set():
                try:
                    generation = self._generation
                    self.call("ping", timeout=max(1.0, min(5.0, deadline - time.monotonic())))
                    with self._lock:
                        if generation != self._generation:
                            continue
                        self._check_isolation()
                        return
                except AgentError as error:
                    if error.code not in ("timeout", "editor_ended"):
                        raise
            if alive() is None:
                raise AgentError("editor_ended")
            time.sleep(0.02)
        raise AgentError("editor_not_isolated" if not self.pipe_lock.locked.is_set() else "timeout")

    def _check_isolation(self) -> None:
        if not self.pipe_lock.active or listening_endpoints(self.pipe_lock.pid):
            raise AgentError("editor_not_isolated")

    def verify_running(self) -> None:
        """Recheck the live editor after startup, including any unexpected replacement process."""
        with self._lock:
            if self.broken or not self._connected.is_set():
                raise AgentError("editor_not_isolated")
            self._check_isolation()

    def take_request(self) -> str | None:
        """The oldest file command the person gave inside the editor (Ctrl+S, File > Save As, ...), once."""
        with self._lock:
            return self._requests.popleft() if self._requests else None

    def call(self, command: str, params: dict[str, Any] | None = None, timeout: float = DEFAULT_TIMEOUT) -> Any:
        if self.broken:
            raise AgentError("editor_ended")
        deadline = time.monotonic() + timeout
        if not self._calls.acquire(timeout=timeout):
            raise AgentError("timeout")
        try:
            self._counter += 1
            identifier = self._counter
            while not self._replies.empty():  # a late answer to an earlier call that timed out
                self._replies.get_nowait()
            with self._lock:
                if command in ("new", "open"):
                    # A prewarmed editor may have been idle since its initial check.
                    self._check_isolation()
                writer = self._writer
            if writer is None:
                raise AgentError("editor_ended")
            line = (json.dumps({"id": identifier, "cmd": command, "params": params or {}}) + "\n").encode()
            if len(line) > editor_agent.MAX_LINE:
                raise AgentError("bad_arguments")
            try:
                os.write(writer, line)
            except OSError as error:
                raise AgentError("editor_ended") from error
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    # The channel stays: an editor that is busy now answers later, and that answer is discarded.
                    raise AgentError("timeout")
                try:
                    reply = self._replies.get(timeout=min(remaining, 0.2))
                except queue.Empty:
                    if self.broken:
                        raise AgentError("editor_ended") from None
                    continue
                if reply.get("id") != identifier:
                    continue
                if "error" in reply:
                    raise AgentError(str(reply["error"]))
                return reply.get("ok")
        finally:
            self._calls.release()

    def close(self) -> None:
        self.broken = True
        with self._lock:
            writer, self._writer = self._writer, None
        if writer is not None:
            with contextlib.suppress(OSError):
                os.close(writer)
        self.pipe_lock.close()


def profile_additions(profile: Path, program: Path, arguments: Sequence[str]) -> list[str]:
    """Puts the agent into a new launch's profile and returns the arguments that make LibreOffice load it."""
    target = profile / "ioai_editor_agent.py"
    target.write_bytes(AGENT_SOURCE.read_bytes())
    name = editor_agent.IMPLEMENTATION
    services = profile / "ioai_editor_agent.rdb"
    services.write_text(
        '<?xml version="1.0"?>\n<components xmlns="http://openoffice.org/2010/uno-components">'
        f'<component loader="com.sun.star.loader.Python" uri="vnd.openoffice.pymodule:{target.stem}">'
        f'<implementation name="{name}"><service name="{name}"/></implementation></component></components>\n',
        encoding="utf-8",
    )
    settings = profile / "user" / "registrymodifications.xcu"
    text = settings.read_text(encoding="utf-8")
    jobs = (
        '<item oor:path="/org.openoffice.Office.Jobs/Jobs"><node oor:name="IoaiAgent" oor:op="replace">'
        f'<prop oor:name="Service" oor:op="fuse"><value>{name}</value></prop></node></item>\n'
        '<item oor:path="/org.openoffice.Office.Jobs/Events"><node oor:name="OnStartApp" oor:op="fuse">'
        '<node oor:name="JobList"><node oor:name="IoaiAgent" oor:op="replace"/></node></node></item>\n'
    )
    # The interceptor sees commands of the document's frame. Some shortcuts (Ctrl+O, measured) are dispatched past it,
    # so what is refused is also disabled in LibreOffice's configuration, which holds without the agent.
    disabled = "".join(
        f'<node oor:name="ioai{index}" oor:op="replace"><prop oor:name="Command" oor:op="fuse">'
        f"<value>{command.removeprefix('.uno:')}</value></prop></node>"
        for index, command in enumerate(sorted(editor_agent.BLOCKED))
    )
    jobs += f'<item oor:path="/org.openoffice.Office.Commands/Execute/Disabled">{disabled}</item>\n'
    # Impress otherwise asks for a template in its own dialog when a new presentation is first shown.
    jobs += (
        '<item oor:path="/org.openoffice.Office.Impress/Misc/NewDoc"><prop oor:name="AutoPilot" oor:op="fuse">'
        "<value>false</value></prop></item>\n"
    )
    # Macros stay disabled. Only LibreOffice's banner saying so is not shown: this application says it itself.
    jobs += (
        '<item oor:path="/org.openoffice.Office.UI.Infobar/Enabled"><prop oor:name="MacrosDisabled" oor:op="fuse">'
        "<value>false</value></prop></item>\n"
    )
    # The application has its own Save, export and print controls: LibreOffice's standard toolbar would repeat them.
    for module in ("Writer", "Calc", "Impress"):
        jobs += (
            f'<item oor:path="/org.openoffice.Office.UI.{module}WindowState/UIElements/States">'
            '<node oor:name="private:resource/toolbar/standardbar" oor:op="fuse">'
            '<prop oor:name="Visible" oor:op="fuse">'
            "<value>false</value></prop></node></item>\n"
        )
    closing = "</oor:items>"
    if closing not in text:
        raise OSError("the editor profile could not be prepared")
    settings.write_text(text.replace(closing, jobs + closing), encoding="utf-8")
    declared = [
        line.split("=", 1)[1] for line in (program / "fundamental.ini").read_text(encoding="utf-8").splitlines()
        if line.startswith("URE_MORE_SERVICES=")
    ]
    if len(declared) != 1:
        raise OSError("the editor's service list could not be read")
    return [f"-env:URE_MORE_SERVICES={declared[0]} {services.as_uri()}", *arguments]
