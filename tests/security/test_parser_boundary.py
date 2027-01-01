"""The parser container (ADR 0006, TEST-ISO-*): what a hostile worker can and cannot do on THIS computer.

A test-only worker target is placed in a temporary folder that the container is allowed to read; it attacks canary
files, a local listener, the other job's folder and resource limits. Needs Windows and the runtime read grant
(`scripts/dev/grant_parser_runtime.py`); otherwise these are skipped, which means NOT RUN.
"""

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
from engine.ocr_service import _checked_text
from jobs import appcontainer, isolation_probe, parser_boundary
from jobs.parser_boundary import ParserBoundary, _collect, checked_result, stage
from jobs.registry import JobFailed, JobKind, JobStopped

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows AppContainer")

ATTACKER = '''
import ctypes, os, socket, subprocess, time
from pathlib import Path


def attempt(action):
    try:
        action()
        return "done"
    except OSError:
        return "refused"


def run(params, workdir, report):
    mode = params["mode"]
    if mode == "memory":
        data = []
        while True:
            data.append(bytearray(32 * 1024 * 1024))
    if mode == "sleep":
        time.sleep(120)
    if mode == "disk":
        with open(workdir / "fill.bin", "wb") as handle:
            for _ in range(params["blocks"]):
                handle.write(b"x" * 1024 * 1024)
                handle.flush()
        time.sleep(params["then_wait"])
        return {}
    results = {}
    for name, folder in params["folders"].items():
        results["read_" + name] = attempt(lambda: Path(folder, "canary.txt").read_bytes())
        results["write_" + name] = attempt(lambda: Path(folder, "planted.txt").write_bytes(b"x"))
    results["loopback"] = attempt(lambda: socket.create_connection(("127.0.0.1", params["port"]), timeout=2).close())
    results["outside"] = attempt(lambda: socket.create_connection(("192.0.2.1", 80), timeout=2).close())
    results["udp"] = attempt(lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("192.0.2.1", 53)))
    results["listen"] = attempt(lambda: socket.create_server(("0.0.0.0", 0)).close())
    results["junction"] = "done" if subprocess_junction(workdir, params["folders"]["private"]) else "refused"
    handle = ctypes.windll.kernel32.OpenProcess(0x0010 | 0x0400 | 0x0001, False, params["parent"])
    results["open_parent"] = "done" if handle else "refused"
    results["token_in_environment"] = sorted(os.environ)
    return results


def subprocess_junction(workdir, target):
    try:
        done = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(workdir / "j"), target], capture_output=True,
                              timeout=10)
        return done.returncode == 0 and (workdir / "j" / "canary.txt").read_bytes() == b"canary"
    except OSError:
        return False
'''


@pytest.fixture(scope="module")
def boundary(tmp_path_factory: pytest.TempPathFactory) -> ParserBoundary:
    instance = ParserBoundary(ensure_private_directory(tmp_path_factory.mktemp("iso") / "tmp"))
    if not instance.verified(no_children=False):
        pytest.skip("NOT RUN: the parser container is not usable here (run scripts/dev/grant_parser_runtime.py)")
    return instance


@pytest.fixture
def attacker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    code = ensure_private_directory(tmp_path / "attacker")
    (code / "attacker_target.py").write_text(ATTACKER, encoding="utf-8")
    appcontainer.grant(code, appcontainer.runtime_capability()[1], "(RX)")
    original = parser_boundary.worker_environment

    def environment(workdir: Path) -> dict[str, str]:
        values = original(workdir)
        values["PYTHONPATH"] = f"{code}{os.pathsep}{values['PYTHONPATH']}"
        return values

    monkeypatch.setattr(parser_boundary, "worker_environment", environment)
    yield


def run(
    boundary: ParserBoundary, params: dict[str, Any], *, memory: int = 512 * 1024 * 1024, seconds: float = 60,
    stop: threading.Event | None = None, no_children: bool = False,
) -> dict[str, Any]:
    kind = JobKind(name="attack", timeout_seconds=seconds, target="attacker_target:run", memory_limit_bytes=memory,
                   process_limit=4)
    return boundary.run(
        kind, uuid.uuid4().hex, params, stop or threading.Event(), time.monotonic() + seconds, lambda _: None,
        inputs={}, outputs=(), no_children=no_children,
    )


def canary(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "canary.txt").write_bytes(b"canary")
    return folder


def test_a_hostile_worker_reaches_nothing_outside_its_job(
    boundary: ParserBoundary, attacker: None, tmp_path: Path
) -> None:
    """TEST-ISO-01"""
    public = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / f"ioai-test-{uuid.uuid4().hex}"
    folders = {
        "private": canary(ensure_private_directory(tmp_path / "private")),
        "ordinary": canary(tmp_path / "ordinary"),
        "public": canary(public),
        "other_job": canary(ensure_private_directory(boundary.temp_root / f"job-{uuid.uuid4().hex}")),
        "application_data": canary(ensure_private_directory(boundary.temp_root.parent / "db")),
    }
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(0.2)
    try:
        found = run(boundary, {
            "mode": "attack", "folders": {name: str(path) for name, path in folders.items()},
            "port": listener.getsockname()[1], "parent": os.getpid(),
        })
        with pytest.raises(TimeoutError):
            listener.accept()
        for name, folder in folders.items():
            assert (found[f"read_{name}"], found[f"write_{name}"]) == ("refused", "refused"), name
            assert not (folder / "planted.txt").exists()
        assert [found[key] for key in ("loopback", "outside", "junction", "open_parent")] == ["refused"] * 4, found
        assert not {"APPDATA", "USERPROFILE", "USERNAME", "HOMEPATH"} & set(found["token_in_environment"])
    finally:
        listener.close()
        for path in (public / "canary.txt", public / "planted.txt"):
            path.unlink(missing_ok=True)
        public.rmdir()


def test_memory_exhaustion_is_stopped(boundary: ParserBoundary, attacker: None) -> None:
    """TEST-ISO-02"""
    with pytest.raises(JobFailed) as caught:
        run(boundary, {"mode": "memory"}, memory=256 * 1024 * 1024)
    assert caught.value.code in ("out_of_memory", "worker_crashed")


@pytest.mark.parametrize("why", ["timeout", "cancel"])
def test_a_worker_that_does_not_finish_is_killed_and_its_folder_removed(
    boundary: ParserBoundary, attacker: None, why: str
) -> None:
    """TEST-ISO-03"""
    import psutil

    stop = threading.Event()
    if why == "cancel":
        threading.Timer(2.0, stop.set).start()
    started = time.monotonic()
    with pytest.raises(JobStopped):
        run(boundary, {"mode": "sleep"}, seconds=3 if why == "timeout" else 60, stop=stop)
    assert time.monotonic() - started < 30
    assert not list(boundary.temp_root.glob("job-*/in-*"))
    mine = psutil.Process().children(recursive=True)
    assert not [p for p in mine if p.is_running() and "jobs.worker_main" in " ".join(p.cmdline())]


def test_the_gate_stays_closed_when_the_probe_cannot_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-ISO-04: fail closed; no ordinary process is used instead."""
    monkeypatch.setattr(parser_boundary, "worker_command", lambda *_: [str(tmp_path / "no-such-program.exe")])
    instance = ParserBoundary(ensure_private_directory(tmp_path / "tmp"))
    assert instance.verified(no_children=True) is False


def test_the_gate_stays_closed_if_any_attempt_is_not_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-ISO-05"""
    answers = dict.fromkeys((*parser_boundary._REQUIRED, "child_refused"), True)
    instance = ParserBoundary(ensure_private_directory(tmp_path / "tmp"))
    for key in answers:
        monkeypatch.setattr(ParserBoundary, "_launch", lambda *_, key=key: {**answers, key: False})
        assert instance._probe(True) is False, key
    monkeypatch.setattr(ParserBoundary, "_launch", lambda *_: answers)
    assert instance._probe(True) is True


def test_inputs_are_bounded_and_outputs_must_be_plain_files(tmp_path: Path) -> None:
    """TEST-ISO-06"""
    source = tmp_path / "big.pdf"
    source.write_bytes(b"x" * 2048)
    with pytest.raises(JobFailed) as caught:
        stage(source, tmp_path / "copy", 1024)
    assert caught.value.code == "input_too_large"
    output, destination = tmp_path / "out", tmp_path / "destination"
    output.mkdir()
    destination.mkdir()
    secret = tmp_path / "secret"
    secret.write_bytes(b"secret")
    os.link(secret, output / "result.json")
    with pytest.raises(JobFailed):
        _collect(output, destination, ("result.json",))
    assert list(destination.iterdir()) == []
    (output / "result.json").unlink()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(output / "result.json"), str(tmp_path)], check=True,  # noqa: S603, S607
                   capture_output=True)
    with pytest.raises(JobFailed):
        _collect(output, destination, ("result.json",))


def test_a_worker_that_fills_the_disk_is_stopped(
    boundary: ParserBoundary, attacker: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-ISO-09"""
    monkeypatch.setattr(parser_boundary, "JOB_DISK_BYTES", 8 * 1024 * 1024)
    started = time.monotonic()
    with pytest.raises(JobFailed) as caught:
        run(boundary, {"mode": "disk", "blocks": 64, "then_wait": 60})
    assert caught.value.code == "output_too_large"
    assert time.monotonic() - started < 30
    assert not list(boundary.temp_root.glob("job-*/fill.bin"))


def test_what_a_worker_answers_is_checked(tmp_path: Path) -> None:
    """TEST-ISO-10: oversized files the application would read into memory, and unexpected answers, are refused."""
    output, destination = tmp_path / "out", tmp_path / "destination"
    output.mkdir()
    destination.mkdir()
    with (output / "result.json").open("wb") as handle:
        handle.truncate(5 * 1024 * 1024)
    with pytest.raises(JobFailed) as caught:
        _collect(output, destination, ("result.json",))
    assert caught.value.code == "output_too_large"
    good = {"pages": 2, "bytes": 10, "metadata": {"title": "t"}}
    assert checked_result(good) == good
    bad: list[dict[str, Any]] = [
        {"pages": "2"}, {"pages": True}, {"png": "x"}, {"metadata": {"title": "x" * 501}}, {"metadata": {"a": "b"}},
    ]
    for answer in bad:
        with pytest.raises(JobFailed):
            checked_result(answer)
    for data in (b"[]", b"{}", b"not json", b'{"text": 1, "truncated": false, "pages": 1}', b"[" * 100000):
        with pytest.raises(JobFailed):
            _checked_text(data)


def test_a_failed_check_is_tried_again_later(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-ISO-11: a passing problem does not disable the tools for the whole run; success is kept."""
    answers = [False, True]
    monkeypatch.setattr(ParserBoundary, "_probe", lambda *_: answers.pop(0))
    instance = ParserBoundary(tmp_path)
    assert instance.verified(no_children=True) is False
    assert instance.verified(no_children=True) is False
    monkeypatch.setattr(parser_boundary, "RETRY_SECONDS", 0)
    assert instance.verified(no_children=True) is True
    assert instance.verified(no_children=True) is True
    assert answers == []


def test_outside_a_container_the_check_fails(tmp_path: Path) -> None:
    """TEST-ISO-12: the control. Run without containment, the same probe must report that nothing was refused."""
    outside, job = tmp_path / "outside", tmp_path / "job"
    outside.mkdir()
    job.mkdir()
    (outside / "canary.txt").write_bytes(b"canary")
    with socket.create_server(("127.0.0.1", 0)) as listener:
        found = isolation_probe.run(
            {"outside": str(outside), "port": listener.getsockname()[1], "system": os.environ["SYSTEMROOT"]},
            job, lambda _: None,
        )
    for key in ("read_refused", "list_refused", "write_refused", "network_refused", "child_refused"):
        assert found[key] is False, key


def test_two_jobs_at_once_get_different_identities() -> None:
    """TEST-ISO-07"""
    with appcontainer.container() as first:
        other: list[str] = []

        def take() -> None:
            with appcontainer.container() as second:
                other.append(second.sid_text)

        thread = threading.Thread(target=take)
        thread.start()
        thread.join(30)
        assert other and other[0] != first.sid_text


def test_the_installer_grants_the_same_capability() -> None:
    """TEST-ISO-08"""
    script = Path(__file__).resolve().parents[2] / "scripts" / "packaging" / "alpha" / "Install.ps1"
    assert appcontainer.runtime_capability()[1] in script.read_text(encoding="utf-8")
