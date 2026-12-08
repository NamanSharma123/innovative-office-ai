"""Editor-protection setup (TEST-PRT). Nothing here elevates or changes the firewall: the runner is replaced, and the
one real PowerShell run uses the read-only Plan action, unelevated."""

import base64
import hashlib
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from test_pdf import Client, client

from engine import protection_setup
from engine.detect import Engine
from engine.netguard import NetworkProtection
from engine.protection_setup import (
    CONSENT_DECLINED,
    ProtectionSetup,
    powershell_command,
    script_path,
)
from jobs.registry import JobContext, JobFailed

__all__ = ["client"]
SCRIPT = script_path()
POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows Firewall")


class Guard:
    def __init__(self, state: str) -> None:
        self.state = state
        self.refreshed = False

    def status(self, *, refresh: bool = False) -> NetworkProtection:
        self.refreshed = self.refreshed or refresh
        return NetworkProtection(self.state)


@pytest.fixture
def program(tmp_path: Path) -> Iterator[Path]:
    folder = tmp_path / "Libre Office ‘x’ it's" / "program"
    folder.mkdir(parents=True)
    for name in ("soffice.exe", "soffice.bin"):
        (folder / name).write_bytes(b"x")
    yield folder


def decoded(arguments: str) -> str:
    return base64.b64decode(arguments.rsplit(" ", 1)[1]).decode("utf-16-le")


def run_job(setup: ProtectionSetup, action: str) -> dict[str, str]:
    handler = setup.job_kind().handler
    assert handler is not None
    context = JobContext("0" * 32, {"action": action}, __import__("threading").Event(), lambda: False, lambda _: None)
    return handler(context)  # type: ignore[return-value]


def engine(program: Path) -> Engine:
    return Engine("available", "26.8.3", program)


def test_the_pinned_hash_is_the_shipped_script() -> None:
    """TEST-PRT-01: changing the script without reviewing the pin fails here."""
    assert hashlib.sha256(SCRIPT.read_bytes()).hexdigest() == protection_setup.SCRIPT_SHA256


def test_a_changed_script_or_unknown_action_is_never_run(program: Path) -> None:
    """TEST-PRT-02"""
    with pytest.raises(ValueError, match="not the one shipped"):
        powershell_command(SCRIPT.read_bytes() + b"\nWrite-Host 'extra'\n", "install", program)
    with pytest.raises(KeyError):
        powershell_command(SCRIPT.read_bytes(), "Install; calc", program)


def test_the_elevated_command_limits_modules_and_quotes_the_folder(program: Path) -> None:
    """TEST-PRT-03"""
    arguments = powershell_command(SCRIPT.read_bytes(), "install", program)
    command = decoded(arguments)
    assert arguments.startswith("-NoProfile -NonInteractive") and "-File" not in arguments
    assert command.startswith("$env:PSModulePath = [Environment]::SystemDirectory")
    assert "it''s" in command and "‘‘x’’" in command
    assert len(arguments) < 32_000  # the Windows command-line limit


@windows
def test_the_same_construction_runs_in_real_powershell(program: Path) -> None:
    """TEST-PRT-04: the encoded command, quotes and all, with the read-only action in place of Install."""
    command = decoded(powershell_command(SCRIPT.read_bytes(), "install", program))
    command = command.replace("-Action Install -ProgramDir", "-Action Plan -ProgramDir").replace("' -Apply\n", "'\n")
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    done = subprocess.run(  # noqa: S603 - fixed program, our own read-only command
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "4 rules in group" in done.stdout and "Nothing was changed" in done.stdout


@windows
@pytest.mark.parametrize(("code", "reason"), [
    (CONSENT_DECLINED, "consent_declined"), (11, "protection_folder_invalid"), (12, "protection_not_verified"),
    (14, "protection_command_failed"), (1, "protection_command_failed"),
])
def test_each_failure_is_reported_as_itself(program: Path, code: int, reason: str) -> None:
    """TEST-PRT-05"""
    setup = ProtectionSetup(engine(program), Guard("protected"), lambda *_: code)  # type: ignore[arg-type]
    with pytest.raises(JobFailed) as failure:
        run_job(setup, "install")
    assert failure.value.code == reason


@windows
@pytest.mark.parametrize("state", ["missing", "ineffective", "unknown"])
def test_success_of_the_script_alone_is_not_success(program: Path, state: str) -> None:
    """TEST-PRT-06: the ordinary check must also say protected."""
    guard = Guard(state)
    setup = ProtectionSetup(engine(program), guard, lambda *_: 0)  # type: ignore[arg-type]
    with pytest.raises(JobFailed) as failure:
        run_job(setup, "install")
    assert failure.value.code == "protection_not_verified" and guard.refreshed


@windows
def test_install_and_remove_succeed_only_with_the_matching_state(program: Path) -> None:
    """TEST-PRT-07"""
    calls: list[tuple[str, str]] = []

    def runner(path: str, arguments: str) -> int:
        calls.append((path, arguments))
        return 0

    installed = ProtectionSetup(engine(program), Guard("protected"), runner)  # type: ignore[arg-type]
    assert run_job(installed, "install") == {"state": "protected"}
    with pytest.raises(JobFailed):
        run_job(installed, "remove")  # still protected: not removed
    removed = ProtectionSetup(engine(program), Guard("missing"), runner)  # type: ignore[arg-type]
    assert run_job(removed, "remove") == {"state": "missing"}
    assert {path.lower() for path, _ in calls} == {POWERSHELL.lower()}


def test_nothing_runs_without_a_usable_libreoffice() -> None:
    """TEST-PRT-08"""
    def forbidden(*_: str) -> int:
        raise AssertionError("must not elevate")

    for state in ("missing", "untrusted", "unsupported"):
        setup = ProtectionSetup(Engine(state, None, None), Guard("missing"), forbidden)  # type: ignore[arg-type]
        assert not setup.available()
        with pytest.raises(JobFailed):
            run_job(setup, "install")


def test_the_api_needs_a_confirmed_known_action(client: Client) -> None:
    """TEST-PRT-09: over HTTP. The client sends no path and receives none."""
    status, found = client.call("GET", "/api/v1/protection/")
    assert status == 200
    assert set(found) == {"network_protection", "problems", "programs", "rule_group", "setup_available"}
    assert found["rule_group"].startswith("Innovative Office AI")
    assert client.call("POST", "/api/v1/protection/check/", {})[0] == 200
    for body in (
        {"action": "install"}, {"action": "install", "confirm": False}, {"action": "plan", "confirm": True},
        {"action": "install", "confirm": True, "program_dir": "C:/x"}, {},
    ):
        assert client.call("POST", "/api/v1/protection/setup/", body)[0] == 400, body

