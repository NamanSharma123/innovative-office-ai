"""The gate and the runner for parsers of untrusted files (PDF and pictures).

`ParserBoundary.verified` starts a real worker in the real container on THIS computer and has it try what it must not
be able to do. Only if every attempt is refused may user files be accepted. Any error means "not verified".

`ParserBoundary.run` copies the inputs into the job's own folder, runs the worker on the copies, and moves only the
expected output files out. The worker never sees the user's file, its folder or the application's data.
"""

import contextlib
import logging
import os
import shutil
import socket
import subprocess
import sys
import sysconfig
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.logging_config import log_event
from core.private_dirs import ensure_private_directory
from jobs import appcontainer
from jobs.process_runner import BACKEND_ROOT, clean_environment, remove_workdir, run_worker
from jobs.registry import JobFailed, JobKind, JobStopped

logger = logging.getLogger("ioai.isolation")

PROBE_SECONDS = 60
MAX_OUTPUT_BYTES = 600 * 1024 * 1024
MAX_OUTPUT_FILE_COUNT = 16
# Files the application itself reads into memory have much smaller limits than files it only copies.
_OUTPUT_LIMITS = {"result.json": 4 * 1024 * 1024, "page.png": 32 * 1024 * 1024}
# The job object cannot limit disk use, so the supervisor watches the job folder: the copies plus this much.
JOB_DISK_BYTES = 1024 * 1024 * 1024
_DISK_CHECK_SECONDS = 0.25
# A failed check is tried again after this long; a passing check is kept for the run.
RETRY_SECONDS = 30
_NUMBERS = frozenset({"width", "height", "pages", "page", "files", "bytes", "input_bytes", "output_bytes", "total"})
_MAX_MATCHES = 500   # search hits: page and count per page, nothing else
_PROPERTIES = frozenset({"title", "author", "subject", "creator", "producer"})
_WORKER_ARGUMENTS = ("-s", "-P", "-B", "-m")
# What the probe must report as true. `child_refused` is added for parsers that get no child processes.
_REQUIRED = ("libraries", "read_refused", "list_refused", "write_refused", "network_refused", "own_folder_writable")


def runtime_folders() -> list[Path]:
    """What the container needs read access to. A packaged build is one folder, granted by its installer."""
    if getattr(sys, "frozen", False):
        return [Path(sys.executable).resolve().parent]
    return [Path(sys.base_prefix), Path(sysconfig.get_paths()["purelib"]), BACKEND_ROOT]


def worker_command(module: str = "jobs.worker_main") -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--worker", module]
    # Not the virtual environment's launcher: it starts a second process.
    return [str(getattr(sys, "_base_executable", sys.executable)), *_WORKER_ARGUMENTS, module]


def worker_environment(workdir: Path) -> dict[str, str]:
    environment = clean_environment(workdir)
    # Windows requires the variable to exist; the job's folder is the only place the worker may write.
    environment["LOCALAPPDATA"] = str(workdir)
    if not getattr(sys, "frozen", False):
        environment["PYTHONPATH"] = os.pathsep.join((str(BACKEND_ROOT), sysconfig.get_paths()["purelib"]))
    return environment


def stage(source: Path, target: Path, limit: int) -> Path:
    """Copies one input into the job folder, bounded. The original is only read."""
    copied = 0
    try:
        with source.open("rb") as origin, target.open("xb") as copy:
            while chunk := origin.read(1024 * 1024):
                copied += len(chunk)
                if copied > limit:
                    raise JobFailed("input_too_large")
                copy.write(chunk)
    except OSError as error:
        raise JobFailed("input_unreadable") from error
    return target


def _collect(output: Path, destination: Path, wanted: tuple[str, ...]) -> None:
    """Moves the expected files, and only plain files, out of the folder the worker could write to."""
    if output.is_symlink() or output.is_junction():
        raise JobFailed("worker_protocol")
    for name in wanted[:MAX_OUTPUT_FILE_COUNT]:
        produced = output / name
        if not produced.exists() and not produced.is_symlink():
            continue
        info = produced.lstat()
        if produced.is_symlink() or produced.is_junction() or not produced.is_file() or info.st_nlink != 1:
            raise JobFailed("worker_protocol")
        if info.st_size > _OUTPUT_LIMITS.get(name, MAX_OUTPUT_BYTES):
            raise JobFailed("output_too_large")
        # A new file in the destination, so it carries that folder's access list and not the container's.
        shutil.copyfile(produced, destination / name)


def checked_result(result: dict[str, Any]) -> dict[str, Any]:
    # Used by the services on every answer from a real parser.
    """The worker read a hostile file, so its answer is untrusted: only the expected names and kinds pass."""
    clean: dict[str, Any] = {}
    for key, value in result.items():
        number = key in _NUMBERS and type(value) is int and 0 <= value < 2**53
        properties = key == "metadata" and isinstance(value, dict) and all(
            name in _PROPERTIES and isinstance(text, str) and len(text) <= 500 for name, text in value.items()
        )
        matches = key == "matches" and isinstance(value, list) and len(value) <= _MAX_MATCHES and all(
            isinstance(hit, dict) and set(hit) == {"page", "count"}
            and all(type(part) is int and 0 < part < 2**31 for part in hit.values())
            for hit in value
        )
        if not (number or properties or matches):
            raise JobFailed("worker_protocol")
        clean[key] = value
    return clean


def folder_bytes(folder: Path) -> int:
    """Size of the plain files below `folder`. Links are not followed."""
    total = 0
    pending = [folder]
    while pending:
        with contextlib.suppress(OSError), os.scandir(pending.pop()) as entries:
            for entry in entries:
                with contextlib.suppress(OSError):
                    if entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                        pending.append(Path(entry.path))
                    else:
                        # Not `entry.stat()`: Windows can give a stale size there for a file that is being written.
                        total += Path(entry.path).lstat().st_size
    return total


class _DiskWatch(threading.Event):
    """The user's stop signal, also set when the job folder grows past its limit."""

    def __init__(self, stop: threading.Event, folder: Path, limit: int) -> None:
        super().__init__()
        self._stop_requested, self._folder, self._limit = stop, folder, limit
        self._next = 0.0
        self.exceeded = False

    def is_set(self) -> bool:
        if not self.exceeded and time.monotonic() >= self._next:
            self._next = time.monotonic() + _DISK_CHECK_SECONDS
            self.exceeded = folder_bytes(self._folder) > self._limit
        return self.exceeded or self._stop_requested.is_set()


def posix_worker() -> Any:
    """The module that runs a sandboxed worker on this system (Mac or Linux)."""
    if sys.platform == "darwin":
        from jobs import macos_worker

        return macos_worker
    from jobs import linux_worker

    return linux_worker


class ParserBoundary:
    def __init__(self, temp_root: Path) -> None:
        self.temp_root = temp_root.resolve() if sys.platform != "win32" else temp_root
        self._passed: set[bool] = set()
        self._failed_at: dict[bool, float] = {}
        self._lock = threading.Lock()

    def _launch(
        self, workdir: Path, kind: JobKind, target: str, params: dict[str, Any], stop: threading.Event,
        deadline: float, report: Callable[[int], None], no_children: bool,
    ) -> dict[str, Any]:
        if sys.platform in ("darwin", "linux"):
            run = posix_worker().run
            request = {"target": target, "params": params, "workdir": str(workdir)}
            return run(worker_command(), worker_environment(workdir), workdir, request, kind.memory_limit_bytes,
                       stop, deadline, report)
        with appcontainer.container() as identity:
            appcontainer.grant(workdir, identity.sid_text, "(M)")
            try:
                request = {"target": target, "params": params, "workdir": str(workdir)}
                return run_worker(
                    worker_command(), worker_environment(workdir), workdir, request, kind.memory_limit_bytes,
                    1 if no_children else kind.process_limit, stop, deadline, report,
                    contain=(identity, no_children),
                )
            finally:
                # The name is used again by later jobs, so a folder that survives must not stay open to it.
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    appcontainer.revoke(workdir, identity.sid_text)

    def verified(self, *, no_children: bool) -> bool:
        """True only if a probe on this computer was refused everything it should be."""
        if no_children in self._passed:
            return True
        with self._lock:
            if no_children in self._passed:
                return True
            failed_at = self._failed_at.get(no_children)
            if failed_at is not None and time.monotonic() - failed_at < RETRY_SECONDS:
                return False
            if self._probe(no_children):
                self._passed.add(no_children)
                return True
            self._failed_at[no_children] = time.monotonic()
            return False

    def _probe(self, no_children: bool) -> bool:
        if sys.platform not in ("darwin", "linux") and not appcontainer.supported():
            return False
        name = uuid.uuid4().hex
        workdir = self.temp_root / f"probe-{name}"
        outside = self.temp_root / f"probe-outside-{name}"
        listener = None
        try:
            ensure_private_directory(workdir)
            ensure_private_directory(outside)
            (outside / "canary.txt").write_bytes(b"canary")
            listener = socket.create_server(("127.0.0.1", 0))
            params = {
                "outside": str(outside), "port": listener.getsockname()[1],
                "system": "" if sys.platform in ("darwin", "linux") else os.environ.get("SYSTEMROOT", r"C:\Windows"),
            }
            kind = JobKind(name="isolation_probe", timeout_seconds=PROBE_SECONDS, target="jobs.isolation_probe:run",
                           memory_limit_bytes=512 * 1024 * 1024, process_limit=4)
            found = self._launch(
                workdir, kind, "jobs.isolation_probe:run", params, threading.Event(), time.monotonic() + PROBE_SECONDS,
                lambda _: None, no_children,
            )
            required = (*_REQUIRED, "child_refused") if no_children or sys.platform != "win32" else _REQUIRED
            if sys.platform != "win32":
                required = (*required, "link_refused", "spawn_refused")
            failed = [key for key in required if found.get(key) is not True]
            if failed:
                log_event(logger, "isolation_not_verified", logging.ERROR, error_code=failed[0])
            return not failed
        except Exception:
            # Whatever went wrong, the answer is "not verified". The log never holds the exception text.
            log_event(logger, "isolation_not_verified", logging.ERROR, error_code="probe_failed")
            return False
        finally:
            if listener is not None:
                listener.close()
            for folder in (workdir, outside):
                with contextlib.suppress(OSError):
                    remove_workdir(folder)

    def run(
        self, kind: JobKind, job_id: str, params: dict[str, Any], stop: threading.Event, deadline: float,
        report: Callable[[int], None], *, inputs: dict[str, int], outputs: tuple[str, ...], no_children: bool,
        folders: dict[str, tuple[list[Path], int]] | None = None,
    ) -> dict[str, Any]:
        """`inputs` names the params holding a path or a list of paths, with the size limit of each file.

        `folders` names params that become a folder in the job holding copies of the given files under their own names.
        `params["staging"]`, if present, receives the files named in `outputs`.
        """
        workdir = ensure_private_directory(self.temp_root / f"job-{job_id}")
        try:
            # Plain sub-folders: they inherit the private job folder's access list, including the container's entry.
            # (`ensure_private_directory` would cut inheritance and the worker could not write its results.)
            output = workdir / "out"
            output.mkdir()
            sent = dict(params)
            number = 0
            for key, limit in inputs.items():
                value = params[key]
                staged = []
                for item in value if isinstance(value, list) else [value]:
                    source = Path(str(item))
                    number += 1
                    staged.append(str(stage(source, workdir / f"in-{number}{source.suffix.lower()}", limit)))
                sent[key] = staged if isinstance(value, list) else staged[0]
            for key, (files, limit) in (folders or {}).items():
                folder = workdir / f"folder-{key}"
                folder.mkdir()
                for source in files:
                    stage(source, folder / source.name, limit)
                sent[key] = str(folder)
            destination = params.get("staging")
            if destination is not None:
                sent["staging"] = str(output)
            if stop.is_set():
                raise JobStopped
            watch = _DiskWatch(stop, workdir, folder_bytes(workdir) + JOB_DISK_BYTES)
            try:
                result = self._launch(workdir, kind, kind.target or "", sent, watch, deadline, report, no_children)
            except (OSError, subprocess.SubprocessError) as error:
                raise JobFailed("worker_unavailable") from error
            except JobStopped:
                if watch.exceeded:
                    raise JobFailed("output_too_large") from None
                raise
            if destination is not None:
                _collect(output, Path(str(destination)), outputs)
            return result
        finally:
            remove_workdir(workdir)


_sandbox_lock = threading.Lock()
_sandbox_passed = False


def sandbox_verified(folder: Path) -> bool:
    """Whether the Mac or Linux sandbox refused everything it should, tried once. A failure is tried again."""
    global _sandbox_passed
    with _sandbox_lock:
        _sandbox_passed = _sandbox_passed or ParserBoundary(folder).verified(no_children=True)
        return _sandbox_passed
