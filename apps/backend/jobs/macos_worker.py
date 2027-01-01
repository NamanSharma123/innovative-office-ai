"""Restricted macOS worker. The runtime may be mapped, job files may only be read/written."""

import json
import queue
import subprocess
import sys
import sysconfig
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import psutil

from jobs.registry import JobFailed, JobStopped

SANDBOX = "/usr/bin/sandbox-exec"
_PROFILE = """
(version 1)
(deny default)
(import "dyld-support.sb")
(allow process-exec (literal (param "PROGRAM")))
(allow sysctl-read)
(allow file-read-metadata (path-ancestors (param "RUNTIME")) (path-ancestors (param "JOB")))
(allow file-read* file-map-executable
    (subpath "/System/Library") (subpath "/usr/lib")
    (subpath (param "RUNTIME")) (subpath (param "CODE")) (subpath (param "LIBRARY")))
(allow file-read* (literal "/dev/urandom") (literal "/dev/null"))
(allow file-write-data (literal "/dev/null"))
(allow file-read* file-write* (subpath (param "JOB")))
(deny file-link file-write-create (require-all (subpath (param "JOB")) (vnode-type SYMLINK)))
"""


def command(args: list[str], workdir: Path) -> list[str]:
    from jobs.process_runner import BACKEND_ROOT

    executable = Path(args[0]).resolve(strict=True)
    if getattr(sys, "frozen", False):
        runtime = code = library = executable.parents[1]
    else:  # a developer's checkout: the interpreter, this code and its installed packages
        runtime, code = Path(sys.base_prefix).resolve(), BACKEND_ROOT
        library = Path(sysconfig.get_paths()["purelib"]).resolve()
        # python.org's launcher starts this program a second time, which the sandbox refuses.
        real = runtime / "Resources/Python.app/Contents/MacOS/Python"
        executable = real if real.is_file() else executable
    job = workdir.resolve(strict=True)
    if any(job.is_relative_to(root) or root.is_relative_to(job) for root in (runtime, code, library)):
        raise JobFailed("worker_unavailable")
    return [SANDBOX, "-D", f"PROGRAM={executable}", "-D", f"RUNTIME={runtime}", "-D", f"CODE={code}",
            "-D", f"LIBRARY={library}",
            "-D", f"JOB={job}", "-p", _PROFILE, str(executable), *args[1:]]


def run(args: list[str], environment: dict[str, str], workdir: Path, request: dict[str, Any],
        memory: int, stop: threading.Event, deadline: float, report: Callable[[int], None]) -> dict[str, Any]:
    if stop.is_set() or time.monotonic() >= deadline:
        raise JobStopped
    return supervise(command(args, workdir), environment, workdir, request, memory, stop, deadline, report)


def supervise(command: list[str], environment: dict[str, str], workdir: Path, request: dict[str, Any],
              memory: int, stop: threading.Event, deadline: float, report: Callable[[int], None]) -> dict[str, Any]:
    """Runs one prepared worker command under the time and memory limits. The Linux worker uses it too."""
    from jobs.process_runner import _drain, _read_lines, _send_request, _supervise

    if stop.is_set() or time.monotonic() >= deadline:
        raise JobStopped
    payload = json.dumps(request).encode() + b"\n"
    lines: queue.Queue[bytes | None] = queue.Queue(maxsize=100)
    with subprocess.Popen(  # noqa: S603 - fixed sandbox and internal worker command
        command, cwd=workdir, env=environment, start_new_session=True,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as process:
        class Limits:
            def is_set(self) -> bool:
                try:
                    if child.memory_info().rss > memory:
                        raise JobFailed("out_of_memory")
                except psutil.NoSuchProcess:
                    pass
                return stop.is_set()

        writer = threading.Thread(target=_send_request, args=(process.stdin, payload),
                                  daemon=True)
        reader = threading.Thread(target=_read_lines, args=(process.stdout, lines), daemon=True)
        try:
            child = psutil.Process(process.pid)
            writer.start()
            reader.start()
            # Limits only needs the Event.is_set() the supervisor calls; it adds the memory ceiling to it.
            return _supervise(process, lines, cast(threading.Event, Limits()), deadline, report)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            if reader.ident is not None:
                _drain(lines, reader)
            if writer.ident is not None:
                writer.join(timeout=5)
