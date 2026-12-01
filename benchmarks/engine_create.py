"""Blank-document creation and native editor opening with the real engine.

Usage: .venv\\Scripts\\python.exe benchmarks\\engine_create.py [runs-per-type]
Runs real jobs through the job service (editor launch replaced for the creation runs), sampling the engine
process tree every 100 ms. Then opens the real editor repeatedly, one synthetic document, warm profile.
"""

import ctypes
import json
import math
import os
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps/backend"), str(ROOT / "apps/desktop")]
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[math.ceil(fraction * len(ordered)) - 1]


class Sampler(threading.Thread):
    """Peak memory and processor time of this process's descendants. A sample can miss short peaks."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.done = threading.Event()
        self.peak_rss = self.peak_private = 0
        self.cpu: dict[int, float] = {}

    def run(self) -> None:
        root = psutil.Process()
        while not self.done.is_set():
            rss = private = 0
            for child in root.children(recursive=True):
                try:
                    memory = child.memory_full_info()
                    times = child.cpu_times()
                except psutil.Error:
                    continue
                rss += memory.rss
                private += memory.uss
                self.cpu[child.pid] = times.user + times.system
            self.peak_rss, self.peak_private = max(self.peak_rss, rss), max(self.peak_private, private)
            self.done.wait(0.1)


def editor_seconds(engine, work: Path, runs: int) -> list[float]:
    import docx

    from engine import editor

    profile = work / "editor-profile"
    profile.mkdir()
    source = work / "benchmark-open.docx"
    document = docx.Document()
    document.add_paragraph("synthetic")
    document.save(str(source))
    user32 = ctypes.windll.user32

    def tree() -> list[psutil.Process]:
        found = []
        for process in psutil.process_iter(["cmdline"]):
            if profile.as_uri().lower() in " ".join(process.info["cmdline"] or []).lower():
                found.append(process)
                try:
                    found.extend(process.children(recursive=True))
                except psutil.Error:
                    continue
        return found

    def visible() -> bool:
        ids = {process.pid for process in tree()}
        hit: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(handle: int, _: int) -> bool:
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
            text = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(wintypes.HWND(handle), text, 512)
            if owner.value in ids and "benchmark-open" in text.value and user32.IsWindowVisible(wintypes.HWND(handle)):
                hit.append(handle)
            return True

        user32.EnumWindows(visit, 0)
        return bool(hit)

    samples = []
    for index in range(runs + 1):
        started = time.perf_counter()
        editor.launch_editor(engine, profile, source)
        try:
            while not visible():
                if time.perf_counter() - started > 90:
                    raise RuntimeError("editor window not seen")
                time.sleep(0.05)
            if index:  # Every launch creates a new profile; the first run only warms the file cache.
                samples.append(time.perf_counter() - started)
        finally:
            processes = tree()
            for process in processes:
                try:
                    process.kill()
                except psutil.Error:
                    continue
            psutil.wait_procs(processes, timeout=15)
            for handle, _ in editor._editors:
                handle.wait(timeout=15)
            # Force-closing the editor leaves its document lock; a new profile would then ask "Document in use".
            (work / f".~lock.{source.name}#").unlink(missing_ok=True)
            time.sleep(0.5)
    return samples


def main() -> int:
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    sys.path.insert(0, str(ROOT / "tests"))
    import personal_guard

    personal_guard.install()
    import django

    django.setup()
    from engine import views as engine_views
    from engine.service import CREATE_KIND
    from ioai_launcher.server import LocalServer
    from jobs.models import Job

    rows: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        work = Path(folder)
        server = LocalServer(work / "data")
        server.start()
        try:
            service, manager = engine_views._service, server.storage.manager  # type: ignore[union-attr]
            if service is None or service.engine.state != "available":
                print("NOT RUN: no supported engine")
                return 1
            service._launcher = lambda *_: None
            engine = service.engine
            for kind, suffix in (("writer", ".docx"), ("sheets", ".xlsx"), ("slides", ".pptx")):
                for index in range(runs):
                    sampler = Sampler()
                    sampler.start()
                    job = manager.submit(CREATE_KIND, {"type": kind, "target": str(work / f"{kind}-{index}{suffix}")})
                    while (current := Job.objects.get(pk=job.pk)).state in ("queued", "running"):
                        time.sleep(0.05)
                    sampler.done.set()
                    sampler.join()
                    if current.state != "succeeded":
                        raise RuntimeError(current.error_code)
                    rows.append({
                        "type": kind, **{k: v for k, v in current.result.items() if k.endswith("_ms")},
                        "queue_wait_ms": (current.started_at - current.created_at).total_seconds() * 1000,
                        "peak_rss_mb": sampler.peak_rss / 1024**2, "peak_uss_mb": sampler.peak_private / 1024**2,
                        "cpu_s": sum(sampler.cpu.values()),
                    })
        finally:
            server.stop()
        opens = editor_seconds(engine, work, runs)
    print(json.dumps({"rows": rows, "editor_open_s": opens}))
    for kind in ("writer", "sheets", "slides"):
        subset = [row for row in rows if row["type"] == kind]
        print(f"{kind} (n={len(subset)})")
        for key in subset[0]:
            if key == "type":
                continue
            values = [float(row[key]) for row in subset]  # type: ignore[arg-type]
            low, high = percentile(values, 0.5), percentile(values, 0.95)
            print(f"  {key}: p50={low:.1f} p95={high:.1f} max={max(values):.1f}")
    print(f"editor_open_s (n={len(opens)}): p50={percentile(opens, 0.5):.2f} p95={percentile(opens, 0.95):.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
