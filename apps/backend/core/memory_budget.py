"""What this computer can spare right now, and whether a piece of work fits. Shared by every heavy feature.

Nothing here changes the computer: it only measures. A workload that does not fit is queued or declined by its owner
with an explanation; no other program is ever closed, and no Windows setting is touched.
"""

import ctypes
import sys
from dataclasses import dataclass

import psutil

MB = 1024 * 1024
# Always left to Windows and the person's other programs.
MIN_RESERVE_BYTES = 512 * MB
RESERVE_FRACTION = 0.06


@dataclass(frozen=True)
class Snapshot:
    total: int
    available: int
    # Memory the system could still promise (physical plus page file). None where it cannot be read.
    commit_headroom: int | None
    cpu_percent: float


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total_phys", ctypes.c_uint64),
        ("avail_phys", ctypes.c_uint64), ("total_page", ctypes.c_uint64), ("avail_page", ctypes.c_uint64),
        ("total_virtual", ctypes.c_uint64), ("avail_virtual", ctypes.c_uint64), ("avail_extended", ctypes.c_uint64),
    ]


def _commit_headroom() -> int | None:
    if sys.platform != "win32":
        return None
    status = _MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.avail_page)


def snapshot() -> Snapshot:
    memory = psutil.virtual_memory()
    return Snapshot(int(memory.total), int(memory.available), _commit_headroom(), psutil.cpu_percent(interval=None))


def reserve(total: int) -> int:
    return max(MIN_RESERVE_BYTES, int(total * RESERVE_FRACTION))


def fits(need: int, now: Snapshot) -> bool:
    """True if `need` bytes can be used and the reserve is still left, in physical and in committed memory."""
    if now.available - reserve(now.total) < need:
        return False
    return now.commit_headroom is None or now.commit_headroom - reserve(now.total) >= need
