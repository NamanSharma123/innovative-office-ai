"""The worker firewall script (TEST-FW-W). Only the read-only action and the refusal are run; no rule is changed."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "security" / "firewall" / "IoaiWorkerFirewall.ps1"

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows Firewall")


def run(*arguments: str) -> tuple[int, str]:
    done = subprocess.run(  # noqa: S603 - fixed program, test arguments
        [r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", str(SCRIPT), *arguments],
        capture_output=True, text=True, timeout=120, check=False,
    )
    return done.returncode, done.stdout


def test_plan_names_both_programs_and_changes_need_apply(tmp_path: Path) -> None:
    """TEST-FW-W-01"""
    app = tmp_path / "app dir"
    assert run("-Action", "Plan", "-AppDir", str(app))[0] == 11
    (app / "_internal" / "tesseract").mkdir(parents=True)
    (app / "InnovativeOfficeAI.exe").write_bytes(b"x")
    (app / "_internal" / "tesseract" / "tesseract.exe").write_bytes(b"x")
    code, output = run("-Action", "Plan", "-AppDir", str(app))
    assert code == 0 and output.count("BLOCK Outbound") == 2 and output.count("BLOCK Inbound") == 2
    for action in ("Install", "Remove"):
        assert run("-Action", action, "-AppDir", str(app))[0] == 13
