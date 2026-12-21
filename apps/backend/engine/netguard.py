"""Read-only check that LibreOffice's programs are covered by the product's network-blocking firewall rules.

Why: LibreOffice's own link settings do not stop every request (a linked video in PPTX/ODP is fetched by Windows
Media Foundation inside soffice.bin even with the hardened profile). The enforceable control is a program-specific
outbound block rule for each LibreOffice program, installed once by an administrator (installer or OEM image) and
verified here. See docs/adr/0004-network-isolation.md and docs/testing/firewall-network-isolation.md.

This module changes nothing. It reads rule properties, so it works without administrator rights. It does NOT prove
that traffic is blocked: only a capture on a test machine does that. It proves that the rules exist and are enabled,
and that the firewall is on, and it fails closed (state is never "protected" on an error).

Windows firewall rules do not filter loopback traffic, and a program rule does not cover SMB (kernel, System
process) or the DNS Client service's lookups. These remain separate acceptance gates.
"""

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

DISPLAY_GROUP = "Innovative Office AI - engine network isolation"
CACHE_SECONDS = 30.0
# The firewall is read with seven bulk queries: about 7 s for 32 rules on a busy computer (14 s per rule and kind).
POWERSHELL_TIMEOUT_SECONDS = 60

# soffice.bin is the process that makes the requests; the others can be started by it or by the user.
_PROGRAM_SUFFIXES = (".exe", ".bin")

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$group = $env:IOAI_FIREWALL_GROUP
# ActiveStore is the EFFECTIVE policy (local rules merged with Group Policy), not only the local store (review H6).
$store = 'ActiveStore'
# Only outbound rules are judged, and skipping the inbound ones halves the time this takes.
$rules = @(Get-NetFirewallRule -DisplayGroup $group -Direction Outbound -PolicyStore $store `
    -ErrorAction SilentlyContinue |
    Where-Object { $_.Direction -eq 'Outbound' })
# One query per kind of filter for ALL rules at once (a query per rule and kind took about 14 s for 32 rules), matched
# to their rule by InstanceID. A rule without a match for some kind is read again alone with the per-rule query, so a
# lookup that fails here can never turn into an empty (looser) value.
function Get-ById($filters) { $map = @{}; foreach ($f in @($filters)) { $map[[string]$f.InstanceID] = $f }; $map }
$apps = Get-ById ($rules | Get-NetFirewallApplicationFilter)
$addresses = Get-ById ($rules | Get-NetFirewallAddressFilter)
$ports = Get-ById ($rules | Get-NetFirewallPortFilter)
$types = Get-ById ($rules | Get-NetFirewallInterfaceTypeFilter)
$aliases = Get-ById ($rules | Get-NetFirewallInterfaceFilter)
$services = Get-ById ($rules | Get-NetFirewallServiceFilter)
$securities = Get-ById ($rules | Get-NetFirewallSecurityFilter)
$out = @()
foreach ($rule in $rules) {
    $id = [string]$rule.InstanceID
    $app = $apps[$id]; $address = $addresses[$id]; $port = $ports[$id]; $interface = $types[$id]
    $alias = $aliases[$id]; $service = $services[$id]; $security = $securities[$id]
    if ($null -eq $app) { $app = $rule | Get-NetFirewallApplicationFilter }
    if ($null -eq $address) { $address = $rule | Get-NetFirewallAddressFilter }
    if ($null -eq $port) { $port = $rule | Get-NetFirewallPortFilter }
    if ($null -eq $interface) { $interface = $rule | Get-NetFirewallInterfaceTypeFilter }
    if ($null -eq $alias) { $alias = $rule | Get-NetFirewallInterfaceFilter }
    if ($null -eq $service) { $service = $rule | Get-NetFirewallServiceFilter }
    if ($null -eq $security) { $security = $rule | Get-NetFirewallSecurityFilter }
    $out += [pscustomobject]@{
        name = [string]$rule.Name; enabled = [string]$rule.Enabled; direction = [string]$rule.Direction
        action = [string]$rule.Action; profile = [string]$rule.Profile; program = [string]$app.Program
        policy_store = [string]$rule.PolicyStoreSourceType
        # PrimaryStatus says whether the rule is in force. Status is a sentence about how it was read.
        primary_status = [string]$rule.PrimaryStatus
        package = [string]$app.Package; local_user = [string]$security.LocalUser
        remote_user = [string]$security.RemoteUser; remote_machine = [string]$security.RemoteMachine
        local_address = ($address.LocalAddress -join ',')
        remote_address = ($address.RemoteAddress -join ',')
        protocol = [string]$port.Protocol
        local_port = ($port.LocalPort -join ',')
        remote_port = ($port.RemotePort -join ',')
        interface_alias = ($alias.InterfaceAlias -join ',')
        interface_type = [string]$interface.InterfaceType; service = [string]$service.Service
        authentication = [string]$security.Authentication
    }
}
$profiles = @(Get-NetFirewallProfile -PolicyStore $store | ForEach-Object {
    [pscustomobject]@{
        name = [string]$_.Name; enabled = [string]$_.Enabled; allow_local_rules = [string]$_.AllowLocalFirewallRules
    }
})
# A third-party firewall that registers itself takes over enforcement while these settings still read "on".
# Bit 0x1000 of productState means that product is switched on.
$others = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct |
    Where-Object { ([int]$_.productState -band 0x1000) -ne 0 }).Count
[pscustomobject]@{ rules = $out; profiles = $profiles; other_firewalls = $others } | ConvertTo-Json -Compress -Depth 4
"""

# Every filter of a rule must be unrestricted, or the rule does not cover all traffic of the program.
_ANY_FIELDS = ("local_address", "remote_address", "protocol", "local_port", "remote_port",
               "interface_type", "interface_alias", "service")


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
    """Every LibreOffice program, subfolders included (its Python interpreter is one of those).

    Any of them could be started by the engine or by the user.
    """
    try:
        if not program_directory.is_dir():
            return []
        # rglob can silently omit unreadable subtrees. A partial inventory cannot prove coverage.
        pending = [program_directory]
        programs = []
        while pending:
            folder = pending.pop()
            if folder.is_symlink() or folder.is_junction():
                return []
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_symlink() or entry.is_junction():
                        return []
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
                    elif Path(entry.name).suffix.lower() in _PROGRAM_SUFFIXES:
                        programs.append(entry.path)
        return sorted(programs)
    except OSError:
        return []


def system_directory() -> str:
    """The Windows directory from the operating system, not from an inheritable environment variable (review L2)."""
    if sys.platform == "win32":
        import ctypes

        buffer = ctypes.create_unicode_buffer(260)
        if ctypes.windll.kernel32.GetSystemWindowsDirectoryW(buffer, 260):
            return buffer.value
    return os.environ.get("SYSTEMROOT", r"C:\Windows")


def canonical(path: str) -> str:
    """Resolves links and 8.3 names where the file exists, so that text differences cannot hide or fake a match."""
    try:
        return os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError):
        return os.path.normcase(os.path.normpath(path))


def fetch_windows_rules() -> dict[str, object]:
    """Read-only. Fixed argument list, no shell, the group name passed through the environment."""
    system_root = system_directory()
    shell = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    environment = {
        "SYSTEMROOT": system_root, "PATH": str(Path(system_root) / "System32"), "IOAI_FIREWALL_GROUP": DISPLAY_GROUP,
        # Only the system's own modules, so that a module in the user's Documents cannot answer for the firewall.
        "PSModulePath": str(Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "Modules"),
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
    required = {canonical(program) for program in programs}
    if not required:
        return NetworkProtection("unknown", ("no LibreOffice programs found",))
    problems: list[str] = []
    profiles = _as_list(data.get("profiles"))
    if len(profiles) != 3 or {p.get("name") for p in profiles if isinstance(p.get("name"), str)} != {
        "Domain", "Private", "Public"
    }:
        problems.append("incomplete firewall profile inventory")
    if any(str(profile.get("enabled")).lower() not in ("true", "1") for profile in profiles):
        problems.append("a firewall profile is off")
    # Absent or unreadable counts as present: the answer must be a plain zero.
    if type(data.get("other_firewalls")) is not int or data.get("other_firewalls") != 0:
        problems.append("another firewall product is in charge, or this could not be ruled out")
    if any(str(p.get("allow_local_rules")).lower() not in ("true", "notconfigured") for p in profiles):
        # Group Policy may ignore local rules altogether. Local rules then do nothing, whatever they say.
        problems.append("policy ignores local firewall rules")
    covered: set[str] = set()
    for rule in _as_list(data.get("rules")):
        path = rule.get("program")
        # Never resolve a UNC target supplied by a rule. Resolution alone can trigger DNS/SMB.
        if not isinstance(path, str) or not path:
            continue
        if not all(isinstance(rule.get(key), str) for key in (
            "authentication", "local_user", "remote_user", "remote_machine", "package", "policy_store"
        )):
            continue
        program = os.path.normcase(path)
        unrestricted = all(str(rule.get(key, "")).lower() in ("any", "*") for key in _ANY_FIELDS)
        good = (
            unrestricted
            and str(rule.get("authentication", "")).lower() in ("notrequired", "")
            and str(rule.get("primary_status", "")).upper() == "OK"
            # A rule limited to one user, computer or app package leaves everyone else uncovered.
            and all(str(rule.get(key, "")).lower() in ("any", "") for key in ("local_user", "remote_user",
                                                                             "remote_machine"))
            and not str(rule.get("package", ""))
            and str(rule.get("enabled")).lower() in ("true", "1")
            and str(rule.get("direction")).lower() == "outbound"
            and str(rule.get("action")).lower() == "block"
            and str(rule.get("profile")).lower() in ("any", "domain, private, public", "all", "0x7fffffff")
            and str(rule.get("policy_store", "")).lower() in ("local", "persistentstore", "1")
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
        self._querying = threading.Lock()

    def status(self, *, refresh: bool = False) -> NetworkProtection:
        if sys.platform != "win32" and self._fetch is fetch_windows_rules:
            return NetworkProtection("unsupported", ("only implemented for Windows",))
        # One query at a time: callers arriving together wait for it and share its answer instead of each starting
        # PowerShell. The age of an answer still counts from when its query began, and `refresh` never reuses one.
        if not refresh and (fresh := self._fresh()):
            return fresh
        with self._querying:
            if not refresh and (fresh := self._fresh()):
                return fresh
            started = time.monotonic()
            result = self._compute()
            self._cached = (started, result)
            return result

    def _fresh(self) -> NetworkProtection | None:
        cached = self._cached
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        return None

    def _compute(self) -> NetworkProtection:
        if self._directory is None:
            return NetworkProtection("unknown", ("LibreOffice was not found",))
        try:
            return evaluate(self._fetch(), required_programs(self._directory))
        except (OSError, ValueError, subprocess.SubprocessError):
            return NetworkProtection("unknown", ("the firewall could not be read",))
