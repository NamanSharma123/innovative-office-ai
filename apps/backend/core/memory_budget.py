"""What this computer can spare right now, and whether a piece of work fits. Shared by every heavy feature.

Nothing here changes the computer: it only measures. A workload that does not fit is queued or declined by its owner
with an explanation; no other program is ever closed, and no Windows setting is touched.
"""

import ctypes
import sys
import threading
import time
from collections.abc import Callable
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


class Ledger:
    """One shared account of the memory that work which has just been admitted will still take.

    A new editor or job only shows in `available` once it has actually grown, so two things admitted a moment apart
    would both see the same free memory and together overshoot it. Every admission therefore also counts what was
    promised to starts that have not settled yet. Work for the document the person is editing has priority: a
    background job is admitted only if an editor's floor is still free after it, while any document is open.
    Nothing is closed, paused or taken away from work that is already running."""

    # A start normally ends its promise itself (the editor is ready, the job has ended); this is only the backstop.
    SETTLE_SECONDS = 25.0
    EDITOR_HEADROOM_BYTES = 250 * MB

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._promised: dict[str, tuple[int, float]] = {}
        # Set by whoever hosts documents: how many are open now. Zero means no editor needs protecting.
        self.documents_open: Callable[[], int] = lambda: 0

    def pending(self) -> int:
        """Bytes promised to starts that may not show in the measured free memory yet."""
        now = self._clock()
        with self._lock:
            self._promised = {owner: entry for owner, entry in self._promised.items() if entry[1] > now}
            return sum(need for need, _ in self._promised.values())

    def room_for(self, need: int, now: Snapshot, *, background: bool = False) -> bool:
        """True if `need` fits after what is already promised (and, for background work, after an editor's headroom)."""
        extra = self.pending()
        if background and self.documents_open() > 0:
            extra += self.EDITOR_HEADROOM_BYTES
        return fits(need + extra, now)

    def promise(self, owner: str, need: int) -> None:
        """Records that `owner` has just started and will grow by about `need` bytes over the next seconds."""
        with self._lock:
            self._promised[owner] = (need, self._clock() + self.SETTLE_SECONDS)

    def release(self, owner: str) -> None:
        with self._lock:
            self._promised.pop(owner, None)

    def reset(self) -> None:
        """Forgets every promise and every document count. For tests, which share this one process."""
        with self._lock:
            self._promised.clear()
        self.documents_open = lambda: 0


ledger = Ledger()
