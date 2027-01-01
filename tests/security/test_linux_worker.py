"""The Linux parser sandbox: a hostile worker tries what it must not be able to do, each with a control."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from core.private_dirs import ensure_private_directory
from jobs import linux_worker, parser_boundary
from jobs.parser_boundary import ParserBoundary
from jobs.registry import JobFailed, JobKind, JobStopped

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="NOT RUN: Linux only")

ATTACKER = '''
import ctypes, os, signal, socket, subprocess, sys, threading, time
from pathlib import Path

def attempt(action):
    try:
        action()
    except (PermissionError, ChildProcessError):
        return "refused"
    except OSError as error:
        return f"errno {error.errno}"
    return "done"

def call(number, *arguments):
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    if libc.syscall(number, *arguments) < 0:
        raise OSError(ctypes.get_errno(), "refused")

def attack(params, workdir):
    other = Path(params["other"])
    found = {
        "read": attempt(lambda: (other / "canary.txt").read_bytes()),
        "list": attempt(lambda: os.listdir(other)),
        "overwrite": attempt(lambda: (other / "canary.txt").write_bytes(b"x")),
        "create": attempt(lambda: (other / "new.txt").write_bytes(b"x")),
        "delete": attempt(lambda: (other / "canary.txt").unlink()),
        "truncate": attempt(lambda: os.truncate(other / "canary.txt", 0)),
        "chmod": attempt(lambda: os.chmod(other / "canary.txt", 0o644)),
        "chmod_folder": attempt(lambda: os.chmod(other, 0o755)),
        "utime": attempt(lambda: os.utime(other / "canary.txt", (1, 1))),
        "xattr": attempt(lambda: os.setxattr(other / "canary.txt", "user.x", b"x")),
        "symlink": attempt(lambda: os.symlink(other / "canary.txt", workdir / "link")),
        "hardlink": attempt(lambda: os.link(other / "canary.txt", workdir / "hard")),
        "move_in": attempt(lambda: os.rename(other / "canary.txt", workdir / "moved")),
        "home": attempt(lambda: os.listdir(params["home"])),
        "passwd": attempt(lambda: Path("/etc/passwd").read_bytes()),
        "environment_of_parent": attempt(lambda: Path(f"/proc/{params['parent']}/environ").read_bytes()),
        "tcp": attempt(lambda: socket.create_connection(("127.0.0.1", params["port"]), timeout=2).close()),
        "udp": attempt(lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM)),
        "unix": attempt(lambda: socket.socket(socket.AF_UNIX)),
        "fork": attempt(os.fork),
        "program": attempt(lambda: subprocess.run(["/usr/bin/true"])),
        "replace_self": attempt(lambda: os.execv("/usr/bin/true", ["true"])),
        "signal_parent": attempt(lambda: os.kill(params["parent"], 0)),
        "signal_parent_thread": attempt(lambda: call(234, params["parent"], params["parent"], 0)),
        "trace_parent": attempt(lambda: call(101, 16, params["parent"], 0, 0)),
        "limits_of_parent": attempt(lambda: call(302, params["parent"], 7, 0, ctypes.create_string_buffer(16))),
        "io_uring": attempt(lambda: call(425, 1, ctypes.create_string_buffer(120))),
        "namespace": attempt(lambda: call(272, 0x10000000)),
        "x32": attempt(lambda: call(0x40000000 + 39)),
        "own_write": attempt(lambda: (workdir / "mine.txt").write_bytes(b"x")),
        "own_read": attempt(lambda: (workdir / "mine.txt").read_bytes()),
    }
    seen = []
    thread = threading.Thread(target=lambda: seen.append(1))
    thread.start(); thread.join()
    found["thread"] = "done" if seen else "refused"
    found["names"] = sorted(os.environ)
    return found

def run(params, workdir, report):
    mode = params["mode"]
    if mode == "attack":
        return attack(params, workdir)
    if mode == "memory":
        kept = [bytearray(64 * 1024 * 1024) for _ in range(64)]
        return {"kept": len(kept)}
    if mode == "sleep":
        time.sleep(300)
    return {}
'''
CONTROL = '''
import json
p = json.loads(sys.argv[1])
file = Path(p["other"]) / "canary.txt"
print(json.dumps({
    "read": attempt(file.read_bytes), "chmod": attempt(lambda: os.chmod(file, 0o600)),
    "tcp": attempt(lambda: socket.create_connection(("127.0.0.1", p["port"]), timeout=2).close()),
    "program": attempt(lambda: subprocess.run(["/usr/bin/true"])),
    "signal_parent": attempt(lambda: os.kill(p["parent"], 0)),
    "symlink": attempt(lambda: os.symlink(file, "link")),
}))
'''
ALLOWED = {"own_write", "own_read", "thread"}


@pytest.fixture
def boundary(tmp_path: Path) -> ParserBoundary:
    return ParserBoundary(ensure_private_directory(tmp_path / "tmp"))


@pytest.fixture
def target() -> Iterator[str]:
    """The attacker's code is placed beside the workers: the sandbox lets a worker read program files only."""
    place = Path(linux_worker.__file__).parent / f"attacker_{uuid.uuid4().hex}.py"
    place.write_text(ATTACKER, encoding="utf-8")
    yield f"jobs.{place.stem}:run"
    place.unlink()


def start(boundary: ParserBoundary, target: str, params: dict[str, Any], *, memory: int = 512, seconds: float = 40,
          stop: threading.Event | None = None) -> dict[str, Any]:
    kind = JobKind(name="attack", timeout_seconds=seconds, target=target,
                   memory_limit_bytes=memory * 1024 * 1024, process_limit=1)
    return boundary.run(kind, uuid.uuid4().hex, params, stop or threading.Event(), time.monotonic() + seconds,
                        lambda _: None, inputs={}, outputs=(), no_children=True)


@linux_only
def test_the_sandbox_is_verified_on_this_computer(tmp_path: Path) -> None:
    """TEST-LNX-01: the product's own start-up check."""
    assert ParserBoundary(ensure_private_directory(tmp_path / "tmp")).verified(no_children=True)


@linux_only
def test_a_hostile_worker_reaches_nothing_outside_its_job(
    boundary: ParserBoundary, target: str, tmp_path: Path
) -> None:
    """TEST-LNX-02"""
    other = ensure_private_directory(tmp_path / "other")
    (other / "canary.txt").write_bytes(b"canary")
    with socket.create_server(("127.0.0.1", 0)) as listener:
        params = {"mode": "attack", "other": str(other), "home": str(Path.home()), "parent": os.getpid(),
                  "port": listener.getsockname()[1]}
        found = start(boundary, target, params)
        # Control: without the sandbox the same attempts succeed, so a refusal means something.
        (tmp_path / "free").mkdir()
        control = subprocess.run(  # noqa: S603 - fixed test program
            [sys.executable, "-c", ATTACKER + CONTROL, json.dumps(params)], timeout=30,
            cwd=tmp_path / "free", capture_output=True, text=True, check=True,
        )
    assert set(json.loads(control.stdout).values()) == {"done"}, control.stdout
    assert not {"HOME", "USER", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS"} & set(found.pop("names"))
    assert {key for key, value in found.items() if value == "done"} == ALLOWED, found
    # Landlock answers a link or move between folders with "other device" (18).
    for key in ("hardlink", "move_in"):
        assert found.pop(key) in ("refused", "errno 18")
    assert {value for key, value in found.items() if key not in ALLOWED} == {"refused"}, found
    assert (other / "canary.txt").read_bytes() == b"canary" and len(list(other.iterdir())) == 1


@linux_only
@pytest.mark.parametrize("why", ["memory", "timeout", "cancel"])
def test_limits_end_the_worker(boundary: ParserBoundary, target: str, why: str) -> None:
    """TEST-LNX-03"""
    import psutil

    stop = threading.Event()
    if why == "cancel":
        threading.Timer(1.5, stop.set).start()
    started = time.monotonic()
    with pytest.raises(JobFailed if why == "memory" else JobStopped) as caught:
        start(boundary, target, {"mode": "memory" if why == "memory" else "sleep"}, memory=256, stop=stop,
              seconds=3 if why == "timeout" else 40)
    if isinstance(caught.value, JobFailed):
        assert caught.value.code == "out_of_memory"
    assert time.monotonic() - started < 20
    assert not [p for p in psutil.Process().children(recursive=True) if p.status() != psutil.STATUS_ZOMBIE]
    assert not list(boundary.temp_root.iterdir())


@linux_only
def test_nothing_runs_if_the_sandbox_cannot_be_made(tmp_path: Path) -> None:
    """TEST-LNX-04: fail closed. A job folder that does not exist makes the first step fail."""
    done = subprocess.run(
        [sys.executable, "-s", "-P", "-B", "-m", "jobs.linux_worker"], input=b"{}\n", capture_output=True, timeout=30,
        check=False, env={"PYTHONPATH": str(parser_boundary.BACKEND_ROOT), linux_worker._MODULE: "jobs.worker_main",
                          linux_worker._JOB: str(tmp_path / "missing"), linux_worker._MEMORY: "536870912"},
    )
    assert (done.returncode, done.stdout) == (3, b"")


def test_only_the_two_workers_can_be_started(tmp_path: Path) -> None:
    """TEST-LNX-05"""
    with pytest.raises(JobFailed):
        linux_worker._command(["python", "-m", "os"], {}, tmp_path.resolve(), 1)
    command, environment = linux_worker._command(["python", "-m", "jobs.worker_main"], {}, tmp_path.resolve(), 1)
    assert command == ["python", "-m", "jobs.linux_worker"]
    assert environment[linux_worker._MODULE] == "jobs.worker_main"
    # A job folder above or inside the program would open the program to the worker.
    with pytest.raises(JobFailed):
        linux_worker._command(["python", "-m", "jobs.worker_main"], {}, parser_boundary.BACKEND_ROOT, 1)


def test_the_filter_has_whole_steps_and_ends_with_a_decision() -> None:
    """TEST-LNX-06"""
    steps = linux_worker._filter(1234)
    assert len(steps) % 8 == 0 and len(steps) // 8 < 4096
    assert steps[-8:-6] == b"\x06\x00"
    assert len(set(linux_worker._REFUSED)) == len(linux_worker._REFUSED)
