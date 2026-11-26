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


def snapshot(data_directory: Path) -> dict[str, Any]:
    """Each process is counted once. Unavailable counters are reported as None, never as zero.

    RSS sums can count memory shared between processes more than once.
    """
    root = psutil.Process()
    try:
        children = root.children(recursive=True)
    except (psutil.Error, OSError):
        children = []
    backend = _rss(root)
    child_values = [value for value in (_rss(child) for child in children) if value is not None]
    try:
        # Non-blocking: utilisation since the previous call; the first value of a process is not meaningful.
        cpu: float | None = psutil.cpu_percent(interval=None) / 100
    except (psutil.Error, OSError):
        cpu = None
    try:
        disk: int | None = int(psutil.disk_usage(str(data_directory)).free)
    except (psutil.Error, OSError):
        disk = None
    if backend is not None:
        metrics.PROCESS_RSS.labels("backend").set(backend)
    metrics.PROCESS_RSS.labels("children").set(sum(child_values))
    if cpu is not None:
        metrics.CPU_RATIO.set(cpu)
    if disk is not None:
        metrics.DISK_FREE.set(disk)
    return {
        "backend_rss_bytes": backend,
        "children_rss_bytes": sum(child_values),
        "child_processes": len(children),
        "cpu_utilization_ratio": cpu,
        "disk_free_bytes": disk,
    }
