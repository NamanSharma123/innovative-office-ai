"""Developer step for Windows: says why the parser container cannot be verified on this computer.

    .venv\\Scripts\\python.exe scripts\\dev\\diagnose_parser_container.py

Runs the product's own probe, in the product's own container, in a temporary folder with no document in it. The product
throws the worker's error output away because it can quote a document; here it is kept and printed. Changes nothing.
Ends with 0 only if the container was verified.
"""

import contextlib
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps" / "backend"), str(ROOT / "apps" / "desktop")]

from core.private_dirs import ensure_private_directory  # noqa: E402
from jobs import parser_boundary  # noqa: E402
from jobs.registry import JobKind  # noqa: E402


def main() -> int:
    print("command", parser_boundary.worker_command())
    for folder in parser_boundary.runtime_folders():
        print("program folder", folder, "| really", folder.resolve())
    passed = True
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as raw:
        root = ensure_private_directory(Path(raw) / "tmp")
        boundary = parser_boundary.ParserBoundary(root)
        for no_children in (True, False):
            errors = Path(raw) / f"errors-{no_children}.txt"
            errors.touch()
            job = ensure_private_directory(root / f"job-{no_children}")
            outside = ensure_private_directory(root / f"outside-{no_children}")
            (outside / "canary.txt").write_bytes(b"canary")
            kind = JobKind(name="isolation_probe", timeout_seconds=60, target="jobs.isolation_probe:run",
                           memory_limit_bytes=512 * 1024 * 1024, process_limit=4)
            params = {"outside": str(outside), "port": 9, "system": os.environ.get("SYSTEMROOT", r"C:\Windows")}
            print("== children refused:", no_children)
            with mock.patch.object(os, "devnull", str(errors)):
                try:
                    print("result", boundary._launch(job, kind, kind.target, params, threading.Event(),
                                                     time.monotonic() + 60, lambda _: None, no_children))
                except Exception:
                    traceback.print_exc(file=sys.stdout)
            with contextlib.suppress(OSError):
                print("worker said:", errors.read_text(encoding="utf-8", errors="replace")[-4000:] or "(nothing)")
            verified = boundary.verified(no_children=no_children)
            print("verified", verified)
            passed = passed and verified
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
