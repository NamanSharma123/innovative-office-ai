"""Runs one process job under limits: private work folder, clean environment, bounded protocol, kill."""

import contextlib
import json
import logging
import os
import queue
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

from core.logging_config import log_event
from core.private_dirs import ensure_private_directory
from jobs.registry import JobFailed, JobKind, JobStopped

logger = logging.getLogger("ioai.jobs")

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MAX_LINE_BYTES = 64 * 1024
EXIT_GRACE_SECONDS = 2.0
_CODE = re.compile(r"[a-z0-9_]{1,64}")
# Only what the interpreter and Windows need. PYTHON*, proxies and user variables are not inherited.
_KEEP_ENVIRONMENT = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
# One thread per native math library, so that workers do not oversubscribe the processor.
_THREAD_LIMITS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


def worker_environment(workdir: Path, python_paths: tuple[Path, ...]) -> dict[str, str]:
    environment = {name: os.environ[name] for name in _KEEP_ENVIRONMENT if name in os.environ}
    system_root = environment.get("SYSTEMROOT")
    environment["PATH"] = str(Path(system_root) / "System32") if system_root else "/usr/bin:/bin"
    environment["TEMP"] = environment["TMP"] = environment["TMPDIR"] = str(workdir)
    environment["PYTHONPATH"] = os.pathsep.join(str(path) for path in (BACKEND_ROOT, *python_paths))
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.update(dict.fromkeys(_THREAD_LIMITS, "1"))
    return environment


def _remove_workdir(workdir: Path, attempts: int = 20) -> None:
    """Windows can release a dead process's file handles slightly late. Leftovers go at the next start."""
    for _ in range(attempts):
        shutil.rmtree(workdir, ignore_errors=True)
        if not workdir.exists():
            return
        time.sleep(0.05)
    log_event(logger, "job_workdir_left", logging.WARNING)


def _read_lines(stream: IO[bytes], lines: queue.Queue[bytes | None]) -> None:
    try:
        while True:
            line = stream.readline(MAX_LINE_BYTES + 1)
            if not line:
                break
            # The queue is bounded: a flooding worker blocks on its pipe instead of filling memory.
            lines.put(line)
            if len(line) > MAX_LINE_BYTES:
                break
    except (OSError, ValueError):
        pass
    lines.put(None)


def run_process_job(
    kind: JobKind,
    job_id: str,
    params: dict[str, Any],
    temp_root: Path,
    stop: threading.Event,
    deadline: float,
    report: Callable[[int], None],
) -> dict[str, Any]:
    """Returns the result, or raises JobFailed or JobStopped. The whole process tree is gone on return."""
    if sys.platform != "win32":
        raise JobFailed("unsupported_platform")
    from ioai_launcher.process_group import ProcessGroup

    workdir = ensure_private_directory(temp_root / f"job-{job_id}")
    group = None
    reader = None
    process = None
    try:
        group = ProcessGroup(memory_limit_bytes=kind.memory_limit_bytes, process_limit=kind.process_limit)
        process = group.spawn(
            [sys.executable, "-s", "-P", "-B", "-m", "jobs.worker_main"],
            stdin=-1, stdout=-1, stderr=-3, cwd=str(workdir), env=worker_environment(workdir, kind.python_paths),
        )
        assert process.stdin is not None and process.stdout is not None  # noqa: S101 - pipes were requested
        request = {"target": kind.target, "params": params, "workdir": str(workdir)}
        try:
            process.stdin.write(json.dumps(request).encode() + b"\n")
            process.stdin.close()
        except OSError as error:
            raise JobFailed("worker_crashed") from error
        lines: queue.Queue[bytes | None] = queue.Queue(maxsize=100)
        reader = threading.Thread(target=_read_lines, args=(process.stdout, lines), daemon=True)
        reader.start()
        return _supervise(process, lines, stop, deadline, report)
    except OSError as error:
        raise JobFailed("worker_unavailable") from error
    finally:
        if group is not None:
            group.close()
        if reader is not None:
            reader.join(timeout=5)
        if process is not None:
            for stream in (process.stdin, process.stdout):
                # Closing a pipe that the dead worker never read can report a broken pipe.
                if stream is not None and not (reader is not None and reader.is_alive()):
                    with contextlib.suppress(OSError):
                        stream.close()
        _remove_workdir(workdir)


def _supervise(
    process: Any,
    lines: queue.Queue[bytes | None],
    stop: threading.Event,
    deadline: float,
    report: Callable[[int], None],
) -> dict[str, Any]:
    result: dict[str, Any] | None = None
    error: str | None = None
    exited_at: float | None = None
    while True:
        if stop.is_set() or time.monotonic() >= deadline:
            raise JobStopped
        if process.poll() is not None:
            exited_at = exited_at or time.monotonic()
            # A grandchild can keep the pipe open after the worker has ended.
            if time.monotonic() - exited_at > EXIT_GRACE_SECONDS:
                break
        try:
            line = lines.get(timeout=0.05)
        except queue.Empty:
            continue
        if line is None:
            break
        if len(line) > MAX_LINE_BYTES:
            raise JobFailed("worker_protocol")
        try:
            message = json.loads(line)
            if "progress" in message:
                report(max(0, min(99, int(message["progress"]))))
            elif isinstance(message.get("result"), dict):
                result = message["result"]
            elif isinstance(message.get("error"), str) and _CODE.fullmatch(message["error"]):
                error = message["error"]
            else:
                raise JobFailed("worker_protocol")
        except (ValueError, TypeError) as invalid:
            raise JobFailed("worker_protocol") from invalid
    while process.poll() is None:
        if stop.is_set() or time.monotonic() >= deadline:
            raise JobStopped
        time.sleep(0.02)
    if error is not None:
        raise JobFailed(error)
    if result is None or process.returncode != 0:
        raise JobFailed("worker_crashed")
    return result
