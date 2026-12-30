"""Observe synthetic Cocoa runs. New same-user WebKit processes are candidates, not proven children."""

import argparse
import ipaddress
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil


def candidates() -> set[int]:
    return {
        p.pid for p in psutil.process_iter(["name", "uids"])
        if "webkit" in (p.info["name"] or "").lower()
        and p.info["uids"] and p.info["uids"].real == os.getuid()
    }


def measure(mode: str) -> int:
    baseline = candidates()
    start = time.monotonic()
    code = Path(__file__).with_name("macos_editor_window.py")
    task = subprocess.Popen([sys.executable, str(code), "--" + mode])  # noqa: S603
    root = psutil.Process(task.pid)
    seen: set[int] = set()
    helpers: set[int] = set()
    denied: set[int] = set()
    cpu: dict[int, float] = {}
    peak = complete = samples = local = external = 0
    while task.poll() is None:
        try:
            tree = {p.pid for p in root.children(recursive=True)} | {root.pid}
        except psutil.NoSuchProcess:
            break
        extra = candidates() - baseline - tree
        helpers.update(extra)
        seen.update(tree)
        current = combined = 0
        for pid in tree | extra:
            try:
                process = psutil.Process(pid)
                rss = process.memory_info().rss
                if pid in tree:
                    current += rss
                combined += rss
                used = process.cpu_times()
                cpu[pid] = used.user + used.system
                for conn in process.net_connections(kind="inet"):
                    if conn.raddr and not ipaddress.ip_address(conn.raddr.ip).is_loopback:
                        external += 1
                    elif conn.laddr and ipaddress.ip_address(conn.laddr.ip).is_loopback:
                        local += 1
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied:
                denied.add(pid)
        peak = max(current, peak)
        complete = max(combined, complete)
        samples += 1
        time.sleep(0.2)
    duration = time.monotonic() - start
    print(f"{mode} seconds={duration:.2f} polls={samples} tree={len(seen)} WebKit_candidates={len(helpers)} "
          f"denied={len(denied)} loopback_samples={local} external_samples={external} "
          f"peak_tree_MiB={peak/1048576:.1f} peak_with_candidates_MiB={complete/1048576:.1f} "
          f"sampled_cpu_seconds={sum(cpu.values()):.1f}")
    return task.wait() or int(bool(external or denied))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["live", "offline", "assistant"])
    sys.exit(measure(parser.parse_args().mode))
