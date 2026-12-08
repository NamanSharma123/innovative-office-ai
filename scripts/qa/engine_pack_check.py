"""Checks the editor component package without administrator rights or firewall changes. Developer tool.

    .venv\\Scripts\\python.exe scripts\\qa\\engine_pack_check.py <engine pack zip> <new empty folder on a data drive>

Installs the package into the work folder with its own installer, then uses that COPY of LibreOffice to create a
document of each type, restricted. Shows that the copy works from another location and leaves any installed
LibreOffice alone. It does not test installation into Program Files or the firewall rules: that needs a test computer.
"""

import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps" / "backend"), str(ROOT / "apps" / "desktop")]

from core.private_dirs import ensure_private_directory  # noqa: E402
from engine.adapter import create_blank_document  # noqa: E402
from engine.detect import Engine, detect  # noqa: E402
from engine.netguard import required_programs  # noqa: E402

failures: list[str] = []


def check(name: str, passed: bool, detail: str = "") -> None:
    if not passed:
        failures.append(name)
    print(f"{'PASS' if passed else 'FAIL'} {name} {detail}")


def installer(package: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the package this script was given
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",  # noqa: S607
         str(package / "Install-Engine.ps1"), *arguments],
        capture_output=True, text=True, timeout=1200, check=False,
    )


def main() -> int:
    archive, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if work.exists() and any(work.iterdir()):
        raise SystemExit("the work folder must be new or empty")
    package, home = work / "package", work / "home"
    with zipfile.ZipFile(archive) as source:
        source.extractall(package)  # noqa: S202 - built by this repository

    refused = installer(package)
    check("needs_administrator_for_program_files", refused.returncode == 10, f"exit {refused.returncode}")

    victim = next((package / "LibreOffice" / "program").glob("*.xml"), None) or next(
        path for path in (package / "LibreOffice").rglob("*.txt")
    )
    original = victim.read_bytes()
    victim.write_bytes(original + b" ")
    tampered = installer(package, "-Root", str(home), "-NoFirewall")
    check("tampered_file_installs_nothing", tampered.returncode == 1 and not (home / "LibreOffice").exists()
          and not (home / "LibreOffice.new").exists(), tampered.stdout.strip()[-120:])
    victim.write_bytes(original)

    done = installer(package, "-Root", str(home), "-NoFirewall")
    check("installs_into_another_folder", done.returncode == 0, done.stdout.strip()[-120:])
    # Program Files lets every user read it, which the restricted engine relies on. Give the test copy the same.
    subprocess.run(  # noqa: S603 - fixed arguments, the folder this script made
        ["icacls.exe", str(home), "/grant", "*S-1-5-32-545:(OI)(CI)RX", "/Q"], check=True, capture_output=True,  # noqa: S607
        timeout=600,
    )
    program = home / "LibreOffice" / "program"
    check("programs_to_cover", True, str(len(required_programs(program))))

    copy = Engine("available", detect().version, program)
    for kind in ("writer", "sheets", "slides"):
        folder = ensure_private_directory(work / f"job-{kind}")
        try:
            output, timings = create_blank_document(
                copy, kind, folder, "e" * 32, threading.Event(), time.monotonic() + 240, lambda _: None
            )
            check(f"copy_creates_{kind}_restricted", output.stat().st_size > 0, str(timings))
        except Exception as error:  # recorded as a failure
            check(f"copy_creates_{kind}_restricted", False, f"{type(error).__name__}: {error}")

    again = installer(package, "-Root", str(home), "-NoFirewall")
    check("reinstall_replaces_cleanly", again.returncode == 0 and not (home / "LibreOffice.old").exists())
    shutil.rmtree(work, ignore_errors=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
