"""Puts the finished Windows package and its setup program into one folder that installs without internet.

Used by desktop_preview.py on a Windows build computer. The folder holds InnovativeOfficeAI-Setup.exe, `package` and,
if IOAI_PACKAGE_WEBVIEW2 names Microsoft's offline installer of the WebView2 Runtime, `webview2`. That installer is
Microsoft's, is never downloaded here, and may be passed on only under Microsoft's terms.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from windows_setup import RUNTIME, sha256  # noqa: E402

SETUP = "InnovativeOfficeAI-Setup"
# Windows PowerShell and many programs stop at 259 letters. The installed copy's own folder, with the longest user
# name that Windows allows and the name it has while it is replaced, takes this many.
LONGEST_PATH = 259
TARGET_LETTERS = len("C:\\Users\\" + 20 * "x" + "\\AppData\\Local\\Programs\\InnovativeOfficeAI-Preview.previous\\")


def check_lengths(package: Path) -> int:
    """Refuses a package whose files could not be installed for a person with a long name."""
    longest = max((str(item.relative_to(package)) for item in package.rglob("*")), key=len)
    if TARGET_LETTERS + len(longest) > LONGEST_PATH:
        raise RuntimeError(f"Too long for Windows when installed: {longest}")
    return len(longest)


def check_signature(file: Path) -> None:
    """Only Microsoft's own, correctly signed installer is accepted."""
    shell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    modules = str(shell.parent / "Modules")
    found = subprocess.run(  # noqa: S603 - fixed tool; the path travels in a variable, not in the command
        [str(shell), "-NoProfile", "-NonInteractive", "-Command",
         "$s = Get-AuthenticodeSignature -LiteralPath $env:IOAI_FILE; $s.Status; $s.SignerCertificate.Subject"],
        env={**os.environ, "IOAI_FILE": str(file), "PSModulePath": modules}, capture_output=True, text=True, check=True,
        timeout=120).stdout.splitlines()
    if len(found) != 2 or found[0] != "Valid" or "O=Microsoft Corporation," not in found[1]:
        raise RuntimeError("The WebView2 installer is not signed by Microsoft")


def build_program(work: Path, pins: dict[str, str | None], icon: Path) -> Path:
    """One small file with the hashes inside it."""
    work.mkdir()
    (work / "pins.json").write_text(json.dumps(pins), encoding="ascii")
    subprocess.run([  # noqa: S603 - fixed local build entry
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--console", "--name", SETUP,
        "--icon", str(icon), "--add-data", f"{work / 'pins.json'}{os.pathsep}.",
        str(HERE / "windows_setup.py")], cwd=work, check=True)
    return work / "dist" / f"{SETUP}.exe"


def make(package: Path, work: Path, icon: Path) -> Path:
    """Moves the package into the finished folder and returns that folder."""
    check_lengths(package)
    kit = work / SETUP
    kit.mkdir()
    pins: dict[str, str | None] = {"package": sha256(package / "SHA256SUMS.txt"), "webview2": None}
    given = os.environ.get("IOAI_PACKAGE_WEBVIEW2")
    if given:
        runtime = Path(given).resolve(strict=True)
        check_signature(runtime)
        (kit / "webview2").mkdir()
        shutil.copyfile(runtime, kit / "webview2" / RUNTIME)
        pins["webview2"] = sha256(kit / "webview2" / RUNTIME)
    shutil.copyfile(build_program(work / "setup-build", pins, icon), kit / f"{SETUP}.exe")
    package.rename(kit / "package")
    (kit / "README.txt").write_text(
        "Innovative Office AI for Windows x64, unsigned development version. Sample data only.\n\n"
        f"1. Copy this whole folder to the computer or a USB drive.\n2. Start {SETUP}.exe.\n\n"
        "No internet, administrator rights, Python or other tools are needed.\n"
        + ("The WebView2 Runtime is in this folder and is installed only if the computer lacks it.\n" if given else
           "The computer needs the Microsoft Edge WebView2 Runtime, which Windows 11 includes.\n")
        + "Start it again to repair the program. Remove it in Windows Settings, Apps.\n"
        "Your documents and settings stay when the program is upgraded, repaired or removed.\n",
        encoding="ascii", newline="\r\n")
    return kit
