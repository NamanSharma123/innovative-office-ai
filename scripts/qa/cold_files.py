"""Makes the system forget the files it keeps in memory, so that the next start reads them from the disk again.

Only for throwaway test computers: it slows everything else down for a while. Needs an administrator.
"""

import ctypes
import os
import subprocess
import sys
from typing import Any

FLUSH_CHANGED, PURGE_STANDBY = 3, 4  # SYSTEM_MEMORY_LIST_COMMAND
MEMORY_LIST = 80  # SystemMemoryListInformation


def forget() -> None:
    """Raises OSError if this computer does not allow it. A start after that must not be called a cold one."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise OSError("only on a throwaway test computer")
    if sys.platform == "linux":
        try:
            subprocess.run(["/usr/bin/sudo", "-n", "/bin/sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"],
                           check=True, timeout=60, capture_output=True)
        except subprocess.SubprocessError as error:
            raise OSError("the system refused to forget its files") from error
    elif sys.platform == "win32":
        _windows()
    else:
        raise OSError("not written for this system; macos_performance.py does it on a Mac")


def _windows() -> None:
    library: Any = ctypes
    kernel = library.WinDLL("kernel32", use_last_error=True)
    rights = library.WinDLL("advapi32", use_last_error=True)
    system = library.WinDLL("ntdll")

    class Privilege(ctypes.Structure):
        _pack_ = 4
        _layout_ = "ms"
        _fields_ = [("count", ctypes.c_uint32), ("luid", ctypes.c_int64), ("attributes", ctypes.c_uint32)]

    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    rights.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
    rights.LookupPrivilegeValueW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p]
    rights.AdjustTokenPrivileges.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    token, wanted = ctypes.c_void_p(), Privilege(1, 0, 2)  # SE_PRIVILEGE_ENABLED
    luid = ctypes.c_int64()
    if not rights.OpenProcessToken(kernel.GetCurrentProcess(), 0x28, ctypes.byref(token)):  # adjust and query
        raise OSError("no access to this process's rights")
    try:
        if not rights.LookupPrivilegeValueW(None, "SeProfileSingleProcessPrivilege", ctypes.byref(luid)):
            raise OSError("the right does not exist")
        wanted.luid = luid.value
        done = rights.AdjustTokenPrivileges(token, 0, ctypes.byref(wanted), 0, None, None)
        if not done or library.get_last_error():  # it also "succeeds" when the right was not given
            raise OSError("this account may not empty the file cache")
    finally:
        kernel.CloseHandle(token)
    for order in (FLUSH_CHANGED, PURGE_STANDBY):
        command = ctypes.c_int(order)
        status = system.NtSetSystemInformation(MEMORY_LIST, ctypes.byref(command), ctypes.sizeof(command))
        if status:
            raise OSError(f"the system refused to forget its files: {status & 0xFFFFFFFF:#x}")
