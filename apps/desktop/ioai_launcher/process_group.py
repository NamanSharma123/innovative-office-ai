"""Orphan prevention for backend worker processes: a Windows Job Object with kill-on-close.

Only worker trees are placed in a group, never the launcher itself, so that user editor windows are not
killed when the application exits. Limitations: not a sandbox; a child could create a descendant in the
instant before assignment; Linux and macOS are not implemented yet and fail closed.
"""

import subprocess
import sys
from collections.abc import Sequence
from typing import Any


class UnsupportedPlatformError(RuntimeError):
    pass


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _KILL_ON_JOB_CLOSE = 0x2000
    _EXTENDED_LIMIT_INFORMATION = 9

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("a", "b", "c", "d", "e", "f")]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits), ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    def _create_job() -> int:
        handle = _kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        if not _kernel32.SetInformationJobObject(
            handle, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            error = ctypes.WinError(ctypes.get_last_error())
            _kernel32.CloseHandle(handle)
            raise error
        return int(handle)

    def _assign(job: int, process_handle: int) -> None:
        if not _kernel32.AssignProcessToJobObject(job, process_handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def _close(job: int) -> None:
        _kernel32.CloseHandle(job)


class ProcessGroup:
    """Every process started through spawn() dies when the group closes or this process dies."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise UnsupportedPlatformError("supervised process groups are only implemented on Windows")
        self._job: int | None = _create_job()
        self._processes: list[subprocess.Popen[Any]] = []

    def spawn(self, arguments: Sequence[str], **options: Any) -> subprocess.Popen[Any]:
        """Argument list only; a shell is never used."""
        if isinstance(arguments, str | bytes) or options.pop("shell", False):
            raise ValueError("pass an argument list; shells are not allowed")
        if sys.platform != "win32" or self._job is None:
            raise RuntimeError("process group is closed")
        process = subprocess.Popen(list(arguments), shell=False, **options)  # noqa: S603
        try:
            _assign(self._job, int(process._handle))  # type: ignore[attr-defined]
        except OSError:
            # Never leave an unsupervised worker running.
            process.kill()
            process.wait(timeout=10)
            raise
        self._processes.append(process)
        return process

    def close(self, timeout: float = 10.0) -> None:
        if sys.platform == "win32" and self._job is not None:
            _close(self._job)
            self._job = None
        for process in self._processes:
            process.wait(timeout=timeout)
        self._processes.clear()
