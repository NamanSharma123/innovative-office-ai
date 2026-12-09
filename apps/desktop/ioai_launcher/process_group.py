"""Supervision of worker process trees (SR-19, SR-11).

Windows: a job object kills every member when the supervisor closes it or dies, and can cap memory and
process count. A member is created suspended and assigned before it runs. This is supervision and
resource limiting, **not** a security sandbox: members keep the user's rights (T-10).
Other platforms: not implemented yet; supervision there must be built and tested natively.
"""

import contextlib
import subprocess
import sys
import time
from collections.abc import Sequence
from types import TracebackType
from typing import Any, Self

_ALLOWED_OPTIONS = frozenset({"stdin", "stdout", "stderr", "cwd", "env"})



class UnsupportedPlatformError(RuntimeError):
    pass


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    import psutil

    _LIMIT_ACTIVE_PROCESS = 0x00000008
    _LIMIT_JOB_MEMORY = 0x00000200
    _KILL_ON_JOB_CLOSE = 0x00002000
    _LIMIT_JOB_TIME = 0x00000004
    _BASIC_UI_RESTRICTIONS = 4
    # Other processes' window handles, clipboard, system settings, display, global atoms, desktops, log-off.
    _UI_ALL = 0x000000FF
    _EXTENDED_LIMIT_INFORMATION = 9
    _BASIC_ACCOUNTING_INFORMATION = 1
    _CREATE_SUSPENDED = 0x00000004

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _Accounting(ctypes.Structure):
        _fields_ = [
            *((name, ctypes.c_longlong) for name in ("user", "kernel", "period_user", "period_kernel")),
            *((name, wintypes.DWORD) for name in ("page_faults", "total", "active", "terminated")),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in "abcdef"]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]


class ProcessGroup:
    """Every process started through the group, and its descendants, ends when the group closes."""

    def __init__(
        self, memory_limit_bytes: int | None = None, process_limit: int | None = None,
        cpu_seconds: float | None = None, restrict_ui: bool = False, keep_running: bool = False,
    ) -> None:
        if sys.platform != "win32":
            raise UnsupportedPlatformError("supervised process groups are only implemented on Windows")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p
        ]
        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _ExtendedLimits()
        # Breakaway is not allowed.
        # `keep_running` is for a visible editor that must outlive this application (unsaved work). Its limits still
        # apply to it; only the kill on close is dropped, and close() then ends the group's handle, not its members.
        flags = 0 if keep_running else _KILL_ON_JOB_CLOSE
        self._keep_running = keep_running
        if memory_limit_bytes is not None:
            flags |= _LIMIT_JOB_MEMORY
            limits.JobMemoryLimit = memory_limit_bytes
        if process_limit is not None:
            flags |= _LIMIT_ACTIVE_PROCESS
            limits.BasicLimitInformation.ActiveProcessLimit = process_limit
        if cpu_seconds is not None:
            flags |= _LIMIT_JOB_TIME
            # Units of 100 nanoseconds of processor time for the whole job.
            limits.BasicLimitInformation.PerJobUserTimeLimit = int(cpu_seconds * 10_000_000)
        limits.BasicLimitInformation.LimitFlags = flags
        if not kernel32.SetInformationJobObject(
            handle, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            error = ctypes.get_last_error()
            kernel32.CloseHandle(handle)
            raise ctypes.WinError(error)
        if restrict_ui:
            restrictions = wintypes.DWORD(_UI_ALL)
            if not kernel32.SetInformationJobObject(
                handle, _BASIC_UI_RESTRICTIONS, ctypes.byref(restrictions), ctypes.sizeof(restrictions)
            ):
                error = ctypes.get_last_error()
                kernel32.CloseHandle(handle)
                raise ctypes.WinError(error)
        self._kernel32: Any = kernel32
        self._handle: Any = handle
        self._processes: list[subprocess.Popen[bytes]] = []

    def spawn(self, command: Sequence[str], **options: Any) -> subprocess.Popen[bytes]:
        """Arguments are always a list; a shell is never used. Only stream, directory and environment options."""
        if isinstance(command, str | bytes) or set(options) - _ALLOWED_OPTIONS:
            raise ValueError("commands must be argument lists with only stream, cwd and env options")
        if self._handle is None:
            raise RuntimeError("the worker group is closed")
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW | _CREATE_SUSPENDED
        process: subprocess.Popen[bytes] = subprocess.Popen(  # noqa: S603 - argument list, no shell
            list(command), shell=False, close_fds=True, creationflags=flags, **options
        )
        try:
            if not self._kernel32.AssignProcessToJobObject(self._handle, int(process._handle)):  # type: ignore[attr-defined]
                raise OSError("the process could not be assigned to the worker group")
            if sys.platform == "win32":
                psutil.Process(process.pid).resume()
        except Exception:
            # The original error is reported even if the cleanup wait fails.
            process.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=10)
            raise
        self._processes.append(process)
        return process

    def assign(self, process_handle: Any) -> None:
        """For a process created suspended by a caller that needs its own creation attributes."""
        if self._handle is None:
            raise RuntimeError("the worker group is closed")
        if sys.platform != "win32" or not self._kernel32.AssignProcessToJobObject(self._handle, process_handle):
            raise OSError("the process could not be assigned to the worker group")

    def _active_processes(self) -> int | None:
        if sys.platform != "win32":
            return None
        counts = _Accounting()
        if not self._kernel32.QueryInformationJobObject(
            self._handle, _BASIC_ACCOUNTING_INFORMATION, ctypes.byref(counts), ctypes.sizeof(counts), None
        ):
            return None
        return int(counts.active)

    def close(self, timeout: float = 10.0) -> bool:
        """Kills all members and waits until none is left, descendants included. Idempotent.

        False if that could not be confirmed in time. Closing the handle still enforces kill-on-close.
        """
        if self._handle is None:
            return True
        if self._keep_running:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None
            self._processes.clear()
            return True
        deadline = time.monotonic() + timeout
        self._kernel32.TerminateJobObject(self._handle, 1)
        remaining = self._active_processes()
        while remaining and time.monotonic() < deadline:
            time.sleep(0.01)
            remaining = self._active_processes()
        self._kernel32.CloseHandle(self._handle)
        self._handle = None
        clean = remaining == 0
        for process in self._processes:
            try:
                process.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                clean = False
        self._processes.clear()
        return clean

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()
