"""Synthetic process-job targets that misbehave on purpose. Test code; never packaged."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

Report = Callable[[int], None]


class _Coded(Exception):
    code = "synthetic_failure"


def succeed(params: dict[str, Any], workdir: Path, progress: Report) -> dict[str, Any]:
    print("library noise on stdout must not corrupt the protocol", flush=True)
    progress(50)
    (workdir / "scratch.txt").write_text("private", encoding="utf-8")
    return {
        "temp": os.environ["TEMP"],
        "cwd": str(Path.cwd()),
        "leaked": sorted(name for name in os.environ if name.upper().startswith(("PYTHONSTARTUP", "IOAI_SECRET"))),
        "database_imported": "django.db" in sys.modules,
        "echo": params.get("value"),
    }


def fail(params: dict[str, Any], workdir: Path, progress: Report) -> dict[str, Any]:
    raise _Coded("C:\\private\\path and document text")


def unexpected(params: dict[str, Any], workdir: Path, progress: Report) -> dict[str, Any]:
    raise ValueError("C:\\private\\path and document text")


def crash(params: dict[str, Any], workdir: Path, progress: Report) -> dict[str, Any]:
    os._exit(7)


def hang_with_child(params: dict[str, Any], workdir: Path, progress: Report) -> dict[str, Any]:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])  # noqa: S603
    Path(params["pid_file"]).write_text(json.dumps([os.getpid(), child.pid]), encoding="utf-8")
    progress(10)
    time.sleep(120)
    return {}


def exhaust_memory(params: dict[str, Any], workdir: Path, progress: Report) -> dict[str, Any]:
    held = []
    for _ in range(64):
        held.append(bytearray(32 * 1024 * 1024))
    return {"allocated_mb": len(held) * 32}


def flood(params: dict[str, Any], workdir: Path, progress: Report) -> dict[str, Any]:
    return {"huge": "x" * 200_000}


def chatter(params: dict[str, Any], workdir: Path, progress: Report) -> dict[str, Any]:
    while True:
        progress(1)
