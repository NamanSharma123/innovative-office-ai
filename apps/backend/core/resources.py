"""Initial resource snapshot for this process and its descendants (V3-METRICS)."""

from pathlib import Path
from typing import Any

import psutil

from core import metrics


def _rss(process: psutil.Process) -> int | None:
    try:
        return int(process.memory_info().rss)
    except (psutil.Error, OSError):
        return None


_cpu_primed = False


def _cpu_ratio() -> float | None:
    """Non-blocking utilisation since the previous call. The first call has no interval, so it reports None."""
    global _cpu_primed
    try:
        value = psutil.cpu_percent(interval=None) / 100
    except (psutil.Error, OSError):
        return None
    if not _cpu_primed:
        _cpu_primed = True
        return None
    return float(value)


def snapshot(data_directory: Path) -> dict[str, Any]:
    """Each process is counted once. Unavailable counters are reported as None, never as zero.

    RSS sums can count memory shared between processes more than once.
    """
    root = psutil.Process()
    try:
        children: list[psutil.Process] | None = root.children(recursive=True)
    except (psutil.Error, OSError):
        children = None
    backend = _rss(root)
    child_rss: int | None = None
    if children is not None:
        values = [_rss(child) for child in children]
        readable = [value for value in values if value is not None]
        # A partial sum would look like a real total.
        if len(readable) == len(values):
            child_rss = sum(readable)
    cpu = _cpu_ratio()
    try:
        disk: int | None = int(psutil.disk_usage(str(data_directory)).free)
    except (psutil.Error, OSError):
        disk = None
    if backend is not None:
        metrics.PROCESS_RSS.labels("backend").set(backend)
    if child_rss is not None:
        metrics.PROCESS_RSS.labels("children").set(child_rss)
    if cpu is not None:
        metrics.CPU_RATIO.set(cpu)
    if disk is not None:
        metrics.DISK_FREE.set(disk)
    return {
        "backend_rss_bytes": backend,
        "children_rss_bytes": child_rss,
        "child_processes": None if children is None else len(children),
        "cpu_utilization_ratio": cpu,
        "disk_free_bytes": disk,
    }
