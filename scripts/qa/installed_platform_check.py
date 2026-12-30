"""Run installed desktop smoke checks on the actual native platform; not full release acceptance."""

import argparse
import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REQUIRED = frozenset({
    "desktop_shell", "credential_delivery", "editor_host", "editor_isolation", "network_isolation",
    "parser_sandbox", "private_storage", "secret_protection", "engine_detection", "native_packaging",
})


def native_platform(system: str, machine: str) -> str:
    cpu = machine.lower()
    if system == "Windows" and cpu in ("amd64", "x86_64"):
        return "windows"
    if system == "Darwin" and cpu in ("arm64", "aarch64"):
        return "macos-arm64"
    if system == "Darwin" and cpu == "x86_64":
        return "macos-x64"
    if system == "Linux" and cpu in ("amd64", "x86_64"):
        return "linux"
    return "unsupported"


def report_failures(report: Any, platform_name: str) -> list[str]:
    if platform_name == "unsupported" or not isinstance(report, dict) or report.get("platform") != platform_name:
        return ["native_platform_mismatch"]
    capabilities = report.get("capabilities")
    if not isinstance(capabilities, dict):
        return ["capability_report_invalid"]
    return [name for name in sorted(REQUIRED)
            if not isinstance(capabilities.get(name), dict) or capabilities[name].get("state") != "available"]


def smoke_failures(check: Any) -> list[str]:
    if not isinstance(check, dict):
        return ["invalid_check"]
    failures = []
    for key, expected in (("ready", True), ("host", "127.0.0.1"), ("debug", False), ("clean_shutdown", True)):
        actual = check.get(key)
        if type(actual) is not type(expected) or actual != expected:
            failures.append(key)
    port = check.get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        failures.append("port")
    count = check.get("ui_files")
    if type(count) is not int or count < 1:
        failures.append("ui_files")
    isolation = check.get("parser_isolation")
    if not isinstance(isolation, dict) or any(isolation.get(module) is not True for module in ("pdf", "ocr")):
        failures.append("parser_isolation")
    return failures


def run_json(executable: Path, arguments: list[str]) -> dict[str, Any]:
    completed = subprocess.run(  # noqa: S603 - exact installed executable selected by the test operator
        [str(executable), *arguments], capture_output=True, text=True, timeout=240, check=True,
    )
    data = json.loads(completed.stdout)
    if not isinstance(data, dict):
        raise ValueError("invalid JSON report")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path, help="Installed product executable, not source or another office app")
    parser.add_argument("--scratch-root", type=Path, help="Existing private local parent for disposable test profile")
    args = parser.parse_args()
    target = native_platform(platform.system(), platform.machine())
    result: dict[str, Any] = {"platform": target, "source_capability_gaps": [], "installed_smoke": "NOT RUN",
                              "smoke_failures": [], "release_ready": False}
    try:
        executable = args.executable.resolve(strict=True)
        if not executable.is_file() or target == "unsupported":
            raise ValueError("unsupported platform or missing executable")
        result["source_capability_gaps"] = report_failures(run_json(executable, ["--platform-report"]), target)
        parent = args.scratch_root
        # Darwin's default /var/folders goes through a symlink. Use the physical system temp
        # parent before creating the private profile. Explicit operator paths keep all original checks.
        if parent is None and sys.platform == "darwin":
            parent = Path(tempfile.gettempdir()).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="ioai-native-check-", dir=parent) as folder:
            check = run_json(executable, ["--check", "--isolation", "--data-dir", folder])
        result["smoke_failures"] = smoke_failures(check)
        result["installed_smoke"] = "FAIL" if result["smoke_failures"] else "PASS"
    except (OSError, ValueError, subprocess.SubprocessError):
        result["installed_smoke"] = "FAIL"
        result["smoke_failures"] = ["execution_failed"]
    print(json.dumps(result, indent=2))
    # Even PASS here is only a prerequisite: real windows, hostile-file isolation, network capture,
    # round trips, installer integrity, and review are independently required.
    return int(result["installed_smoke"] != "PASS" or bool(result["source_capability_gaps"]))


if __name__ == "__main__":
    sys.exit(main())
