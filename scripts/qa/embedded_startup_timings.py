"""Measures click-to-editable time of a new document in the in-window editor, cold and with a prepared (warm) editor.

Development tool: real LibreOffice, a plain test window, synthetic empty documents, sequential runs.
"click" is the moment `open_untitled` is called; "editable" is when the placed editor window is visible and answering.
It does not include the page's own request and first status poll (up to about 0.4 s in the application).
Usage: python scripts/qa/embedded_startup_timings.py <output-dir> <samples>
"""

import json
import os
import shutil
import statistics
import sys
import threading
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import psutil  # noqa: E402
from embed_support import Shell  # noqa: E402

from core.private_dirs import ensure_private_directory  # noqa: E402
from engine.detect import detect  # noqa: E402
from engine.embed.host import Region  # noqa: E402
from engine.embed.session import EmbeddedSession  # noqa: E402
from engine.embed.windows import WindowsEditorHost  # noqa: E402

MB = 1024 * 1024


def while_pumping(shell: Shell, work: Any) -> None:
    errors: list[BaseException] = []

    def run() -> None:
        try:
            work()
        except BaseException as error:  # reported by the caller
            errors.append(error)

    worker = threading.Thread(target=run)
    worker.start()
    while worker.is_alive():
        shell.pump(0.02)
    if errors:
        raise errors[0]


def memory_of(session: EmbeddedSession) -> int:
    pid = session._editor_pid()  # noqa: SLF001
    return 0 if pid is None else int(psutil.Process(pid).memory_info().rss // MB)


def summary(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)

    def at(q: float) -> float:
        return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]

    return {"samples": len(ordered), "min": ordered[0], "p50": round(statistics.median(ordered), 2),
            "p95": at(0.95), "p99": at(0.99), "max": ordered[-1]}


def main() -> int:
    out, samples = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    root = out / "work"
    shutil.rmtree(root, ignore_errors=True)
    ensure_private_directory(root)
    profiles = ensure_private_directory(root / "profiles")
    engine = detect()
    shell = Shell()
    region = Region(180, 70, 760, 560, 1100)
    seconds: dict[str, list[float]] = {"cold": [], "warm": []}
    idle_mb: list[int] = []
    open_mb: list[int] = []
    failures: list[str] = []
    try:
        for mode in ("cold", "warm"):
            for _ in range(samples):
                session = EmbeddedSession(engine, profiles, root / "untitled", lambda: shell.handle,
                                          lambda pid: WindowsEditorHost(lambda: shell.handle, pid))
                try:
                    if mode == "warm":
                        while_pumping(shell, session.prepare)
                        shell.pump(1.0)
                        idle_mb.append(memory_of(session))
                    began = time.monotonic()
                    while_pumping(shell, lambda s=session: s.open_untitled("writer", region))
                    seconds[mode].append(round(time.monotonic() - began, 2))
                    open_mb.append(memory_of(session))
                except Exception as error:
                    failures.append(f"{mode}: {type(error).__name__}: {getattr(error, 'code', '') or error}")
                finally:
                    session.close()
    finally:
        shell.root.destroy()
        shutil.rmtree(root, ignore_errors=True)
    report = {
        "what": "new Writer document, seconds from open_untitled() to a visible, answering editor",
        "seconds": {mode: summary(values) if values else None for mode, values in seconds.items()},
        "editor_rss_mb": {"spare_idle": summary([float(v) for v in idle_mb]) if idle_mb else None,
                          "document_open": summary([float(v) for v in open_mb]) if open_mb else None},
        "failures": failures, "note": "with fewer than 100 samples p99 is effectively the maximum",
    }
    (out / "startup-timings.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
