"""The network-protection check and its gate on opening user files (read-only; no firewall is changed).

The pure evaluation is driven with data shaped like the real PowerShell output. One test reads the real rules of this
machine without changing them. Whether traffic is really blocked is NOT shown here: it needs the capture procedure.
"""

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

import docx
import pytest

from core.document_access import AccessError
from engine import netguard
from engine.detect import Engine
from engine.netguard import NetworkGuard, NetworkProtection, evaluate, required_programs
from engine.service import EngineService

PROGRAMS = [r"C:\Program Files\LibreOffice\program\soffice.exe", r"C:\Program Files\LibreOffice\program\soffice.bin"]
PROFILES = [
    {"name": n, "enabled": "True", "allow_local_rules": "True"} for n in ("Domain", "Private", "Public")
]


def rule(path: str, **changes: str) -> dict[str, str]:
    base = {"name": "r", "enabled": "True", "direction": "Outbound", "action": "Block", "profile": "Any",
            "program": path, "policy_store": "Local", "primary_status": "OK",
            "package": "", "local_user": "Any", "remote_user": "Any", "remote_machine": "Any",
            "local_address": "Any", "remote_address": "Any", "protocol": "Any", "local_port": "Any",
            "remote_port": "Any", "interface_type": "Any", "interface_alias": "Any",
            "service": "Any", "authentication": "NotRequired"}
    return base | changes


def data(rules: list[dict[str, str]], profiles: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {"rules": rules, "profiles": PROFILES if profiles is None else profiles, "other_firewalls": 0}


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows paths and firewall rules")
def test_every_program_blocked_is_protected() -> None:
    """TEST-NET-01"""
    result = evaluate(data([rule(p) for p in PROGRAMS]), PROGRAMS)
    assert result == NetworkProtection("protected") and result.protected


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows paths and firewall rules")
def test_case_and_slash_differences_in_paths_do_not_hide_a_rule() -> None:
    """TEST-NET-02"""
    rules = [rule(PROGRAMS[0].lower().replace("\\", "/")), rule(PROGRAMS[1].upper())]
    assert evaluate(data(rules), PROGRAMS).protected


def test_no_rules_means_missing() -> None:
    """TEST-NET-03"""
    result = evaluate(data([]), PROGRAMS)
    assert result.state == "missing" and not result.protected and result.problems


@pytest.mark.parametrize(("label", "change"), [
    ("disabled rule", {"enabled": "False"}),
    ("allow rule", {"action": "Allow"}),
    ("inbound only", {"direction": "Inbound"}),
    ("only the Public profile", {"profile": "Public"}),
    ("a different program", {"program": r"C:\Elsewhere\soffice.exe"}),
    ("a rule from group policy that is not local", {"policy_store": "GroupPolicy"}),
    ("limited to one remote address", {"remote_address": "10.0.0.5"}),
    ("limited to one port", {"remote_port": "80"}),
    ("limited to TCP only", {"protocol": "TCP"}),
    ("limited to one adapter", {"interface_alias": "Ethernet"}),
    ("limited to one interface type", {"interface_type": "Wireless"}),
    ("limited to a service", {"service": "dnscache"}),
    ("requires authentication", {"authentication": "Required"}),
    ("a rule that failed to load", {"primary_status": "Error"}),
    ("a rule that is not in force", {"primary_status": "Inactive"}),
    ("no answer about whether it is in force", {"primary_status": ""}),
    ("limited to one user", {"local_user": "O:LSD:(A;;CC;;;S-1-5-21-1-2-3-1005)"}),
    ("limited to one remote user", {"remote_user": "O:LSD:(A;;CC;;;S-1-5-21-1-2-3-1005)"}),
    ("limited to one remote computer", {"remote_machine": "O:LSD:(A;;CC;;;S-1-5-21-1-2-3-1005)"}),
    ("limited to one app package", {"package": "S-1-15-2-1"}),
])
def test_a_rule_that_does_not_really_block_is_ineffective(label: str, change: dict[str, str]) -> None:
    """TEST-NET-04: a present but wrong rule is not protection."""
    rules = [rule(PROGRAMS[0], **change), rule(PROGRAMS[1])]
    result = evaluate(data(rules), PROGRAMS)
    assert result.state == "ineffective" and not result.protected, label


def test_an_uncovered_program_or_a_disabled_firewall_profile_is_ineffective() -> None:
    """TEST-NET-05: every LibreOffice program must be covered, and the firewall must be on."""
    assert evaluate(data([rule(PROGRAMS[0])]), PROGRAMS).state == "ineffective"
    off = [*PROFILES[:2], {"name": "Public", "enabled": "False"}]
    assert evaluate(data([rule(p) for p in PROGRAMS], off), PROGRAMS).state == "ineffective"
    assert evaluate(data([rule(p) for p in PROGRAMS], []), PROGRAMS).state == "ineffective"


def test_policy_that_ignores_local_rules_is_ineffective() -> None:
    """TEST-NET-15 (review H6): Group Policy can switch local rules off; they then do nothing whatever they say."""
    ignoring = [{"name": n, "enabled": "True", "allow_local_rules": "False"} for n in ("Domain", "Private", "Public")]
    result = evaluate(data([rule(p) for p in PROGRAMS], ignoring), PROGRAMS)
    assert result.state == "ineffective" and any("ignores local" in problem for problem in result.problems)


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows paths and firewall rules")
def test_paths_are_compared_after_resolution(tmp_path: Path) -> None:
    """TEST-NET-16 (review M5): a different spelling of the same file counts, a different file does not."""
    real = tmp_path / "program"
    real.mkdir()
    (real / "soffice.exe").write_bytes(b"MZ")
    spelled = str(real / "." / "soffice.exe").upper()
    assert evaluate(data([rule(spelled)]), [str(real / "soffice.exe")]).protected
    other = tmp_path / "other"
    other.mkdir()
    (other / "soffice.exe").write_bytes(b"MZ")
    assert not evaluate(data([rule(str(other / "soffice.exe"))]), [str(real / "soffice.exe")]).protected


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows paths and firewall rules")
def test_a_single_object_from_powershell_json_is_understood() -> None:
    """TEST-NET-06: ConvertTo-Json writes one-element arrays as plain objects."""
    one = {"rules": rule(PROGRAMS[0]), "profiles": PROFILES, "other_firewalls": 0}
    assert evaluate(one, PROGRAMS[:1]).protected


def test_nothing_to_protect_is_unknown_not_protected() -> None:
    """TEST-NET-07"""
    assert evaluate(data([rule(PROGRAMS[0])]), []).state == "unknown"


def test_every_failure_to_find_out_is_unknown_and_never_protected(tmp_path: Path) -> None:
    """TEST-NET-08: fail closed."""
    (tmp_path / "soffice.exe").write_bytes(b"MZ")

    def broken() -> dict[str, Any]:
        raise OSError("no")

    def garbage() -> dict[str, Any]:
        raise ValueError("bad json")

    for fetch in (broken, garbage):
        guard = NetworkGuard(tmp_path, fetch=fetch)
        status = guard.status()
        assert status.state == "unknown" and not status.protected
    assert NetworkGuard(None, fetch=lambda: data([])).status().state == "unknown"
    assert NetworkGuard(tmp_path / "absent", fetch=lambda: data([rule(PROGRAMS[0])])).status().state == "unknown"


def test_the_answer_is_cached_briefly_and_refreshable(tmp_path: Path) -> None:
    """TEST-NET-09"""
    program = tmp_path / "soffice.exe"
    program.write_bytes(b"MZ")
    calls: list[int] = []

    def fetch() -> dict[str, Any]:
        calls.append(1)
        return data([rule(str(program))])

    guard = NetworkGuard(tmp_path, fetch=fetch)
    assert guard.status().protected and guard.status().protected and len(calls) == 1
    guard.status(refresh=True)
    assert len(calls) == 2


def test_simultaneous_callers_share_one_query_and_lost_protection_is_not_remembered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-NET-20"""
    program = tmp_path / "soffice.exe"
    program.write_bytes(b"MZ")
    rules = [rule(str(program))]
    calls: list[int] = []
    release = threading.Event()

    def fetch() -> dict[str, Any]:
        calls.append(1)
        release.wait(5)
        return data(list(rules))

    guard = NetworkGuard(tmp_path, fetch=fetch)
    states: list[str] = []
    threads = [threading.Thread(target=lambda: states.append(guard.status().state)) for _ in range(4)]
    for thread in threads:
        thread.start()
    time.sleep(0.2)
    release.set()
    for thread in threads:
        thread.join(5)
    assert states == ["protected"] * 4 and len(calls) == 1
    # Once the answer is older than the cache time, removed rules are seen by the next caller.
    rules.clear()
    later = time.monotonic() + 31
    monkeypatch.setattr("engine.netguard.time.monotonic", lambda: later)
    assert guard.status().state == "missing" and len(calls) == 2


def test_the_required_programs_are_every_executable_in_the_folder(tmp_path: Path) -> None:
    """TEST-NET-10: child processes and helpers are covered, not only soffice.exe."""
    for name in ("soffice.exe", "soffice.bin", "python.exe", "unopkg.exe", "readme.txt", "x.dll"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "python-core" / "bin").mkdir(parents=True)
    (tmp_path / "python-core" / "bin" / "pythonw.exe").write_bytes(b"x")
    names = {Path(p).name for p in required_programs(tmp_path)}
    assert names == {"soffice.exe", "soffice.bin", "python.exe", "unopkg.exe", "pythonw.exe"}
    assert required_programs(tmp_path / "absent") == []


# --- the gate on opening user files ---------------------------------------------------------------------------------

def make_service(tmp_path: Path, state: NetworkProtection, launched: list[Path]) -> tuple[EngineService, Path]:
    program = tmp_path / "program"
    program.mkdir()
    service = EngineService(Engine("available", program=program), tmp_path, tmp_path,
                            lambda *args: launched.append(args[2]))
    service.opening_enabled = True  # a test-only switch on an instance, as in the other tests
    service.network_protection = lambda: state  # type: ignore[method-assign]
    source = tmp_path / "clean.docx"
    document = docx.Document()
    document.add_paragraph("synthetic")
    document.save(str(source))
    return service, source


@pytest.mark.parametrize("state", ["missing", "ineffective", "unknown", "unsupported"])
def test_opening_is_refused_unless_protection_is_verified(tmp_path: Path, state: str) -> None:
    """TEST-NET-11: fail safe. A clean, valid document is still not opened without the network control."""
    launched: list[Path] = []
    service, source = make_service(tmp_path, NetworkProtection(state), launched)
    with pytest.raises(AccessError, match="network_protection_missing"):
        service.open_in_editor(source)
    assert launched == []


def test_opening_with_verified_protection_still_requires_the_validator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-NET-12: the layers add up; neither replaces the other."""
    from jobs import recent

    monkeypatch.setattr(recent, "record_opened", lambda _path: None)  # the recent-file store needs a database
    launched: list[Path] = []
    service, source = make_service(tmp_path, NetworkProtection("protected"), launched)
    service.open_in_editor(source)
    # The editor gets the private working copy, never the user's file.
    assert len(launched) == 1 and launched[0] != source.resolve() and launched[0].read_bytes() == source.read_bytes()
    from engine.service import DocumentRejectedError

    hostile = tmp_path / "bad.docx"
    hostile.write_bytes(b"not a package")
    with pytest.raises(DocumentRejectedError):
        service.open_in_editor(hostile)
    assert len(launched) == 1


def test_the_shipped_default_still_has_opening_disabled(tmp_path: Path) -> None:
    """TEST-NET-13: the new gate does not turn anything on."""
    from engine import service as engine_service

    assert engine_service.OPENING_USER_FILES_ENABLED is False
    service = EngineService(Engine("available", program=tmp_path), tmp_path, tmp_path, lambda *_: None)
    assert service.opening_enabled is False


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows only")
def test_the_real_firewall_can_be_read_without_changing_it() -> None:
    """TEST-NET-14: read-only query of this machine. The result depends on what the team has installed."""
    fetched = netguard.fetch_windows_rules()
    assert len(netguard._as_list(fetched["profiles"])) == 3
    status = NetworkGuard(Path(r"C:\Program Files\LibreOffice\program")).status(refresh=True)
    assert status.state in {"protected", "missing", "ineffective", "unknown"}
    print("network protection on this machine:", status)


@pytest.mark.parametrize("corrupted", [
    {},
    {"rules": None, "profiles": None},
    {"rules": "not a list", "profiles": 5},
    {"rules": [1, 2, "x", None], "profiles": [None, 3]},
    {"rules": [{"program": None, "enabled": None}], "profiles": [{"name": 1}]},
    {"rules": [{"program": PROGRAMS[0] * 400, "enabled": "True"}], "profiles": PROFILES},
    {"rules": [rule(PROGRAMS[0])] * 5000, "profiles": []},
    {"rules": {"unexpected": "shape"}, "profiles": PROFILES},
])
def test_corrupted_rule_data_is_never_protection_and_never_an_exception(corrupted: dict[str, Any]) -> None:
    """TEST-NET-19 (task 2): missing, disabled, corrupted and ineffective rules all fail safe."""
    result = evaluate(corrupted, PROGRAMS)
    assert not result.protected and result.state in {"missing", "ineffective", "unknown"}
    assert result.problems


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Firewall")
def test_the_query_reports_real_rules_in_the_words_the_check_expects(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-NET-20: runs the product's own query on rules that exist on every Windows, changing nothing.

    Until 2026-12-08 the check expected a status word that Windows never returns, so it could not succeed.
    """
    monkeypatch.setattr(netguard, "DISPLAY_GROUP", "Core Networking")
    found = netguard.fetch_windows_rules()
    rules = netguard._as_list(found["rules"])
    if not rules:
        pytest.skip("NOT RUN: no 'Core Networking' rules (another display language)")
    # These are allow rules, which Windows reports as Inactive while outbound traffic is allowed by default. Enforced
    # block rules report OK (seen on the development computer); the test machine run must confirm it for ours.
    assert {r["primary_status"] for r in rules} <= {"OK", "Inactive", "Degraded", "Error", "Unknown"}
    assert {r["direction"] for r in rules} == {"Outbound"}
    assert any(r["local_user"] in ("Any", "") and r["remote_machine"] in ("Any", "") for r in rules)


@pytest.mark.parametrize("answer", [1, 2, None, "0"])
def test_another_firewall_product_or_no_answer_about_it_is_not_protection(answer: object) -> None:
    """TEST-NET-21: only a plain zero lets Windows' own rules count."""
    found = data([rule(p) for p in PROGRAMS])
    if answer is None:
        del found["other_firewalls"]
    else:
        found["other_firewalls"] = answer
    result = evaluate(found, PROGRAMS)
    assert result.state == "ineffective"


@pytest.mark.parametrize("profiles", [PROFILES[:2], [*PROFILES[:2], PROFILES[1]],
                                      [*PROFILES[:2], {"name": "Public", "enabled": "True"}]])
def test_partial_profile_policy_is_never_protection(profiles: list[dict[str, str]]) -> None:
    assert not evaluate(data([rule(p) for p in PROGRAMS], profiles), PROGRAMS).protected


@pytest.mark.parametrize("value", [False, 0.0])
def test_untyped_provider_count_is_not_proof(value: object) -> None:
    assert not evaluate(data([rule(p) for p in PROGRAMS]) | {"other_firewalls": value}, PROGRAMS).protected


def test_unreadable_helper_folder_invalidates_inventory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "soffice.exe").touch()
    hidden = tmp_path / "helpers"
    hidden.mkdir()
    original = netguard.os.scandir

    def scan(path: Path) -> Any:
        if path == hidden:
            raise PermissionError
        return original(path)

    monkeypatch.setattr(netguard.os, "scandir", scan)
    assert required_programs(tmp_path) == []


def test_launch_rechecks_previously_protected_engine(tmp_path: Path) -> None:
    program = tmp_path / "soffice.exe"
    program.touch()
    answers = iter([data([rule(str(program))]), data([])])
    guard = NetworkGuard(tmp_path, fetch=lambda: next(answers))
    service = EngineService(Engine("available", program=tmp_path), tmp_path, tmp_path, network_guard=guard)
    assert guard.status().protected
    assert not service.network_protection().protected


def test_remote_rule_never_causes_path_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    resolved = []
    original = netguard.canonical

    def observe(value: str) -> str:
        resolved.append(value)
        assert value in PROGRAMS
        return original(value)

    monkeypatch.setattr(netguard, "canonical", observe)
    assert not evaluate(data([rule(r"\\canary.lab.test\share\editor.exe")]), PROGRAMS).protected
    assert resolved == PROGRAMS


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Firewall")
def test_the_bulk_query_gives_exactly_what_the_per_rule_query_gives(monkeypatch: pytest.MonkeyPatch) -> None:
    """The firewall is read with seven bulk queries for speed; the per-rule query it replaced must agree on every field.

    Forcing every lookup into the per-rule fallback (empty maps) runs the old query unchanged. Runs on the product's own
    rules when they exist, else on Windows' own outbound rules of one small group; changes nothing.
    """
    import re
    import subprocess

    legacy = re.sub(
        r"(?m)^\$(apps|addresses|ports|types|aliases|services|securities) = Get-ById .*$",
        r"$\1 = @{}",
        netguard._SCRIPT,
    )
    assert legacy != netguard._SCRIPT and "Get-ById (" not in legacy
    if netguard.fetch_windows_rules().get("rules"):
        group = netguard.DISPLAY_GROUP
    else:
        group = "Core Networking Diagnostics"
        monkeypatch.setattr(netguard, "DISPLAY_GROUP", group)
        if not netguard.fetch_windows_rules().get("rules"):
            pytest.skip("NOT RUN: no product rules and no 'Core Networking Diagnostics' rules on this computer")
    system_root = netguard.system_directory()
    shell = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    environment = {
        "SYSTEMROOT": system_root, "PATH": str(Path(system_root) / "System32"), "IOAI_FIREWALL_GROUP": group,
        "PSModulePath": str(Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "Modules"),
    }

    def run(script: str) -> dict[str, Any]:
        done = subprocess.run(  # noqa: S603 - fixed program, fixed script
            [str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, text=True, timeout=180, check=True, env=environment, stdin=subprocess.DEVNULL,
        )
        return dict(json.loads(done.stdout))

    bulk, per_rule = run(netguard._SCRIPT), run(legacy)

    def ordered(data: dict[str, Any]) -> list[dict[str, str]]:
        return sorted(netguard._as_list(data["rules"]), key=lambda item: item["name"])

    assert ordered(bulk) and ordered(bulk) == ordered(per_rule)
    assert bulk["profiles"] == per_rule["profiles"] and bulk["other_firewalls"] == per_rule["other_firewalls"]
