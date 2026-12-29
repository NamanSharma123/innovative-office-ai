"""Gives back the physical memory of this product's own idle child processes.

An editor whose tab is not shown does nothing, yet its pages stay in physical memory. Trimming its working set tells
Windows that those pages may be taken when needed: they move to the standby or modified lists (counted as available) and
are brought back on use. Nothing is closed, saved or discarded, no other program is touched, and no Windows setting
(page file, registry, services) changes. Only processes that this product started are ever passed in by its callers.
Other systems have their own mechanisms and are added by their platform branches; here they do nothing.
"""

import ctypes
import sys

import psutil

_PROCESS_QUERY_INFORMATION = 0x0400
_PROCESS_SET_QUOTA = 0x0100


def _trim(pid: int) -> bool:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(_PROCESS_QUERY_INFORMATION | _PROCESS_SET_QUOTA, 0, pid)
    if not handle:
        return False
    try:
        return bool(psapi.EmptyWorkingSet(handle))
    finally:
        kernel32.CloseHandle(handle)


def trim_tree(pid: int) -> int:
    """Trims the process `pid` and its children. Returns how many processes were trimmed. Never raises."""
    if sys.platform != "win32":
        return 0
    try:
        family = [psutil.Process(pid), *psutil.Process(pid).children(recursive=True)]
    except psutil.Error:
        return 0
    trimmed = 0
    for process in family:
        try:
            trimmed += 1 if _trim(process.pid) else 0
        except (OSError, psutil.Error):
            continue
    return trimmed
