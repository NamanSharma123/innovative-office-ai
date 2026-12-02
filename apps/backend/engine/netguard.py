"""Read-only check that LibreOffice's programs are covered by the product's network-blocking firewall rules.

Why: LibreOffice's own link settings do not stop every request (a linked video in PPTX/ODP is fetched by Windows
Media Foundation inside soffice.bin even with the hardened profile). The enforceable control is a program-specific
outbound block rule for each LibreOffice program, installed once by an administrator (installer or OEM image) and
verified here. See docs/adr/0004-network-isolation.md and docs/testing/firewall-network-isolation.md.

This module changes nothing. It reads rule properties, so it works without administrator rights. It does NOT prove
that traffic is blocked: only a capture on a test machine does that. It proves that the rules exist and are enabled,
and that the firewall is on, and it fails closed (state is never "protected" on an error).

Windows firewall rules do not filter loopback traffic, and a program rule does not cover SMB (kernel, System
process) or the DNS Client service's lookups. Those gaps are listed in the ADR and are covered by other layers.
"""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

DISPLAY_GROUP = "Innovative Office AI - engine network isolation"
CACHE_SECONDS = 30.0
POWERSHELL_TIMEOUT_SECONDS = 20

# soffice.bin is the process that makes the requests; the others can be started by it or by the user.
_PROGRAM_SUFFIXES = (".exe", ".bin")

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$group = $env:IOAI_FIREWALL_GROUP
$rules = @(Get-NetFirewallRule -DisplayGroup $group -ErrorAction SilentlyContinue)
$out = @()
foreach ($rule in $rules) {
    $filter = $rule | Get-NetFirewallApplicationFilter
    $out += [pscustomobject]@{
        name = [string]$rule.Name; enabled = [string]$rule.Enabled; direction = [string]$rule.Direction
        action = [string]$rule.Action; profile = [string]$rule.Profile; program = [string]$filter.Program
        policy_store = [string]$rule.PolicyStoreSourceType
    }
}
$profiles = @(Get-NetFirewallProfile | ForEach-Object {
    [pscustomobject]@{ name = [string]$_.Name; enabled = [string]$_.Enabled }
})
[pscustomobject]@{ rules = $out; profiles = $profiles } | ConvertTo-Json -Compress -Depth 4
"""


@dataclass(frozen=True)
class NetworkProtection:
    """state: protected | missing | ineffective | unknown | unsupported. Only "protected" allows opening files."""

    state: str
    problems: tuple[str, ...] = field(default_factory=tuple)

    @property
    def protected(self) -> bool:
        return self.state == "protected"


Fetcher = Callable[[], dict[str, object]]


def required_programs(program_directory: Path) -> list[str]:
    """Every LibreOffice program. Any of them could be started by the engine or by the user."""
    try:
        return sorted(
            str(entry) for entry in program_directory.iterdir()
            if entry.is_file() and entry.suffix.lower() in _PROGRAM_SUFFIXES
        )
    except OSError:
        return []


def fetch_windows_rules() -> dict[str, object]:
    """Read-only. Fixed argument list, no shell, the group name passed through the environment."""
    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    shell = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    environment = {
        "SYSTEMROOT": system_root, "PATH": str(Path(system_root) / "System32"), "IOAI_FIREWALL_GROUP": DISPLAY_GROUP,
    }
    done = subprocess.run(  # noqa: S603 - fixed program and script, no user input
        [str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _SCRIPT],
        capture_output=True, text=True, timeout=POWERSHELL_TIMEOUT_SECONDS, check=False, env=environment,
        stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode != 0:
        raise OSError("firewall query failed")
    parsed = json.loads(done.stdout)
    if not isinstance(parsed, dict):
        raise ValueError("unexpected firewall query result")
    return parsed


def _as_list(value: object) -> list[dict[str, str]]:
    # ConvertTo-Json turns a one-element array into an object.
    if isinstance(value, dict):
        return [value]
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def evaluate(data: dict[str, object], programs: Iterable[str]) -> NetworkProtection:
    """Pure function over the fetched data; this is what the unit tests drive."""
    required = {os.path.normcase(os.path.normpath(program)) for program in programs}
    if not required:
        return NetworkProtection("unknown", ("no LibreOffice programs found",))
    problems: list[str] = []
    profiles = _as_list(data.get("profiles"))
    if not profiles or any(str(profile.get("enabled")).lower() not in ("true", "1") for profile in profiles):
        problems.append("a firewall profile is off")
    covered: set[str] = set()
    for rule in _as_list(data.get("rules")):
        program = os.path.normcase(os.path.normpath(str(rule.get("program", ""))))
        good = (
            str(rule.get("enabled")).lower() in ("true", "1")
            and str(rule.get("direction")).lower() == "outbound"
            and str(rule.get("action")).lower() == "block"
            and str(rule.get("profile")).lower() in ("any", "domain, private, public", "all", "0x7fffffff")
            and str(rule.get("policy_store", "")).lower() in ("", "local", "persistentstore", "1")
        )
        if program in required and good:
            covered.add(program)
    missing = len(required - covered)
    if not data.get("rules"):
        return NetworkProtection("missing", ("no network isolation rules are installed", *problems))
    if missing:
        problems.append(f"{missing} of {len(required)} LibreOffice programs have no enabled outbound block rule")
    if problems:
        return NetworkProtection("ineffective", tuple(problems))
    return NetworkProtection("protected")


class NetworkGuard:
    """Caches the answer briefly. Any failure to find out is "unknown", never "protected"."""

    def __init__(self, program_directory: Path | None, fetch: Fetcher | None = None) -> None:
        self._directory = program_directory
        self._fetch = fetch or fetch_windows_rules
        self._cached: tuple[float, NetworkProtection] | None = None

    def status(self, *, refresh: bool = False) -> NetworkProtection:
        if sys.platform != "win32" and self._fetch is fetch_windows_rules:
            return NetworkProtection("unsupported", ("only implemented for Windows",))
        now = time.monotonic()
        if not refresh and self._cached and now - self._cached[0] < CACHE_SECONDS:
            return self._cached[1]
        result = self._compute()
        self._cached = (now, result)
        return result

    def _compute(self) -> NetworkProtection:
        if self._directory is None:
            return NetworkProtection("unknown", ("LibreOffice was not found",))
        try:
            return evaluate(self._fetch(), required_programs(self._directory))
        except (OSError, ValueError, subprocess.SubprocessError):
            return NetworkProtection("unknown", ("the firewall could not be read",))
