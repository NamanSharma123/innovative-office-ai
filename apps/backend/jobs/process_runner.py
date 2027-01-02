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
# The only modules a packaged build will run as a worker (ioai_launcher.__main__).
WORKER_MODULES = ("jobs.worker_main", "engine.validator_worker", "jobs.linux_worker", "jobs.linux_office",
                  "jobs.windows_office")
WORKER_FLAG = "--worker"


def python_command(module: str) -> list[str]:
    """Runs a worker module. A packaged build has no interpreter: the application runs itself in worker mode."""
    if module not in WORKER_MODULES:
        raise ValueError("unknown worker module")
    if getattr(sys, "frozen", False):
        return [sys.executable, WORKER_FLAG, module]
    return [sys.executable, "-s", "-P", "-B", "-m", module]


def clean_environment(workdir: Path) -> dict[str, str]:
    """A minimal environment with private temporary folders. No PYTHON* variables."""
    environment = {name: os.environ[name] for name in _KEEP_ENVIRONMENT if name in os.environ}
    system_root = environment.get("SYSTEMROOT")
    environment["PATH"] = str(Path(system_root) / "System32") if system_root else "/usr/bin:/bin"
    environment["TEMP"] = environment["TMP"] = environment["TMPDIR"] = str(workdir)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.update(dict.fromkeys(_THREAD_LIMITS, "1"))
    return environment


def worker_environment(workdir: Path, python_paths: tuple[Path, ...]) -> dict[str, str]:
    environment = clean_environment(workdir)
    environment["PYTHONPATH"] = os.pathsep.join(str(path) for path in (BACKEND_ROOT, *python_paths))
    return environment


def remove_workdir(workdir: Path, attempts: int = 20) -> None:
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
    workdir = ensure_private_directory(temp_root / f"job-{job_id}")
    try:
        request = {"target": kind.target, "params": params, "workdir": str(workdir)}
        return run_worker(
            python_command("jobs.worker_main"),
            worker_environment(workdir, kind.python_paths), workdir, request,
            kind.memory_limit_bytes, kind.process_limit, stop, deadline, report,
        )
    finally:
        remove_workdir(workdir)


def run_worker(
    command: list[str],
    environment: dict[str, str],
    workdir: Path,
    request: dict[str, Any],
    memory_limit_bytes: int,
    process_limit: int,
    stop: threading.Event,
    deadline: float,
    report: Callable[[int], None],
    contain: tuple[Any, bool] | None = None,
) -> dict[str, Any]:
    """Runs one command that speaks the worker protocol, inside its own limited process group.

    `contain` is (container identity, refuse child processes): the worker then starts inside that AppContainer, with
    processor-time and user-interface limits as well. If that cannot be done, nothing is started.
    """
    if sys.platform != "win32":
        raise JobFailed("unsupported_platform")
    from ioai_launcher.process_group import ProcessGroup

    group = None
    reader = None
    writer = None
    process: Any = None
    lines: queue.Queue[bytes | None] = queue.Queue(maxsize=100)
    try:
        if contain is None:
            group = ProcessGroup(memory_limit_bytes=memory_limit_bytes, process_limit=process_limit)
            process = group.spawn(command, stdin=-1, stdout=-1, stderr=-3, cwd=str(workdir), env=environment)
        else:
            from jobs import appcontainer

            identity, no_children = contain
            group = ProcessGroup(
                memory_limit_bytes=memory_limit_bytes, process_limit=process_limit,
                cpu_seconds=max(1.0, deadline - time.monotonic()), restrict_ui=True,
            )
            process = appcontainer.spawn(
                identity, group, command, environment, workdir, no_children=no_children
            )
        assert process.stdin is not None and process.stdout is not None  # noqa: S101 - pipes were requested
        payload = json.dumps(request).encode() + b"\n"
        writer = threading.Thread(target=_send_request, args=(process.stdin, payload), daemon=True)
        writer.start()
        reader = threading.Thread(target=_read_lines, args=(process.stdout, lines), daemon=True)
        reader.start()
        result = _supervise(process, lines, stop, deadline, report)
        if contain is not None and not group.close():
            # Something may still be running and writing, so nothing it produced is used.
            raise JobFailed("worker_protocol")
        return result
    except OSError as error:
        raise JobFailed("worker_unavailable") from error
    finally:
        if group is not None:
            group.close()
        if reader is not None:
            _drain(lines, reader)
        if writer is not None:
            writer.join(timeout=5)
        if process is not None:
            # A stream still in use by a helper thread is left to that thread.
            for stream, user in ((process.stdin, writer), (process.stdout, reader)):
                if stream is not None and not (user is not None and user.is_alive()):
                    with contextlib.suppress(OSError):
                        stream.close()
            if contain is not None:
                process.close()


def _send_request(stream: IO[bytes], payload: bytes) -> None:
    # A worker that never reads would block this write; killing the group breaks the pipe and ends it.
    with contextlib.suppress(OSError, ValueError):
        stream.write(payload)
    with contextlib.suppress(OSError, ValueError):
        stream.close()


def _drain(lines: queue.Queue[bytes | None], reader: threading.Thread, timeout: float = 5.0) -> None:
    """After the workers are gone, empty the bounded queue so that a blocked reader can finish (review H2)."""
    deadline = time.monotonic() + timeout
    while reader.is_alive() and time.monotonic() < deadline:
        with contextlib.suppress(queue.Empty):
            lines.get(timeout=0.02)
    reader.join(timeout=max(0.0, deadline - time.monotonic()))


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
        try:
            line = lines.get(timeout=0.05)
        except queue.Empty:
            if process.poll() is not None:
                exited_at = exited_at or time.monotonic()
                # A grandchild can keep the pipe open after the worker has ended. Only silence counts: what has already
                # arrived is still read, or a slow computer would throw the result away.
                if time.monotonic() - exited_at > EXIT_GRACE_SECONDS:
                    break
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
        # How it ended, and whether its result had already arrived: enough to tell a crash at work from one at the end.
        log_event(logger, "worker_crashed", logging.ERROR, error_code=f"exit_{process.returncode & 0xFFFFFFFF:08x}",
                  count=int(result is not None))
        raise JobFailed("worker_crashed")
    return result
