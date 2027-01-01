"""The setup program for Windows: installs, upgrades or repairs the application for this user, without internet.

It becomes InnovativeOfficeAI-Setup.exe and lies beside the folder `package` (see windows_kit.py). The program holds
the SHA-256 of the package's own list of files, so a changed list, script or program file stops it before anything is
installed. The work is done by the package's Install.ps1, which puts the old copy back if something fails.

    InnovativeOfficeAI-Setup.exe [--quiet] [--target FOLDER] [--desktop-shortcut] [--log FILE]

No administrator rights. Nothing is downloaded. No file type is taken over: opening Office files from elsewhere stays
closed (ADR 0003). Exit codes: 0 done, 1 failed, 2 cancelled or wrong use.
"""

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

TITLE = "Innovative Office AI Setup"
FOLDER = "InnovativeOfficeAI-Preview"
MARKER, MARKER_TEXT = ".ioai-installed", "Innovative Office AI desktop preview"
RUNTIME = "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
# Microsoft's documented place for the version of the installed runtime.
RUNTIME_KEY = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
OLDEST_WINDOWS = 17763
SPARE_BYTES = 500 * 1024 * 1024


class Refused(Exception):
    """Nothing was installed. The text is shown to the person."""


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_list(package: Path, expected: str) -> dict[str, str]:
    """The package's list of files, only if it is the one this program was built with."""
    path = package / "SHA256SUMS.txt"
    if not path.is_file():
        raise Refused("The folder 'package' is missing beside this program. Copy the whole setup folder.")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise Refused("The package does not belong to this setup program, or it was changed.")
    return {name: digest for digest, name in (line.split("  ", 1) for line in data.decode().splitlines())}


def check_file(package: Path, name: str, listed: dict[str, str]) -> Path:
    path = package / name
    if name not in listed or not path.is_file() or sha256(path) != listed[name]:
        raise Refused(f"A setup file is damaged: {name}")
    return path


def installed_version(target: Path) -> str | None:
    """None if this product is not there. Another program's folder is refused by Install.ps1 as well."""
    marker = target / MARKER
    if not marker.is_file() or not marker.read_text(encoding="utf-8-sig").startswith(MARKER_TEXT):
        return None
    version = target / "VERSION.txt"
    return version.read_text(encoding="utf-8-sig").strip() if version.is_file() else "0"


def check_lengths(target: Path, listed: dict[str, str]) -> None:
    """Windows PowerShell copies no path of 260 letters or more. `.previous` is added while a copy is replaced."""
    if len(f"{target}.previous\\") + max(map(len, listed)) > 259:
        raise Refused("The name of that folder is too long. Choose a shorter one.")


def order(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def plan(installed: str | None, offered: str) -> str:
    if installed is None:
        return "install"
    if order(installed) > order(offered):
        raise Refused(f"A newer version ({installed}) is installed. It was not replaced by {offered}.")
    return "repair" if installed == offered else "upgrade"


def space_needed(package: Path) -> int:
    """The new copy. An old copy already takes its place and is removed only after the new one is complete."""
    return sum(item.stat().st_size for item in package.rglob("*") if item.is_file()) + SPARE_BYTES


def check_space(package: Path, target: Path) -> None:
    place = next(folder for folder in (target, *target.parents) if folder.exists())
    needed, free = space_needed(package), shutil.disk_usage(place).free
    if free < needed:
        raise Refused(f"Not enough free space: {needed // 1024 ** 2} MB are needed, {free // 1024 ** 2} MB are free.")


def runtime_version() -> str | None:
    """The version of Microsoft's WebView2 Runtime, which shows the application's window."""
    import winreg as registry

    reg: Any = registry
    for root, key in ((reg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{RUNTIME_KEY}"),
                      (reg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{RUNTIME_KEY}"),
                      (reg.HKEY_CURRENT_USER, rf"Software\{RUNTIME_KEY}")):
        try:
            with reg.OpenKey(root, key) as opened:
                version = str(reg.QueryValueEx(opened, "pv")[0])
        except OSError:
            continue
        if version and version != "0.0.0.0":  # noqa: S104 - Microsoft's value for "not installed", no address
            return version
    return None


def provide_runtime(base: Path, expected: str | None, run: Callable[..., Any],
                    version: Callable[[], str | None]) -> None:
    """Installs Microsoft's own offline installer from the setup folder, only if this computer lacks the runtime."""
    if version():
        return
    installer = base / "webview2" / RUNTIME
    if expected is None or not installer.is_file():
        raise Refused("Microsoft Edge WebView2 Runtime is not installed, and this setup folder does not hold it.")
    if sha256(installer) != expected:
        raise Refused("The WebView2 installer in the setup folder was changed.")
    print("Installing Microsoft Edge WebView2 Runtime ...", flush=True)
    done = run([str(installer), "/silent", "/install"], timeout=900, check=False)
    if not version():
        raise Refused(f"Microsoft Edge WebView2 Runtime could not be installed (code {done.returncode}).")


def install_command(package: Path, target: Path, action: str, desktop: bool, log: Path | None) -> list[str]:
    shell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    # For this one script, whose hash was checked. A policy set by the computer's administrator still wins.
    command = [str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
               str(package / "Install.ps1"), "-Target", str(target), "-Register"]
    if action != "install":
        command.append("-Upgrade")
    if desktop:
        command.append("-DesktopShortcut")
    if log:
        command += ["-LogFile", str(log)]
    return command


def clean_environment() -> dict[str, str]:
    """PowerShell 7 puts its modules before those of Windows PowerShell, which then lacks Get-FileHash."""
    modules = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/Modules"
    return {**{key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"},
            "PSModulePath": str(modules)}


class Screen:
    """Questions and messages in Windows' own message box; with --quiet none at all."""

    def __init__(self, quiet: bool) -> None:
        self.quiet = quiet

    def _box(self, text: str, kind: int) -> int:
        return int(ctypes.windll.user32.MessageBoxW(None, text, TITLE, kind))  # type: ignore[attr-defined, unused-ignore]

    def confirm(self, text: str) -> bool:
        return self.quiet or self._box(text, 0x1 | 0x40) == 1

    def choose(self, text: str) -> bool:
        return not self.quiet and self._box(text, 0x4 | 0x20) == 6

    def tell(self, text: str, failed: bool = False) -> None:
        print(text, flush=True)
        if not self.quiet:
            self._box(text, 0x10 if failed else 0x40)


QUESTIONS = {
    "install": "Innovative Office AI will be installed for your Windows account.\n\nFolder: {target}\n"
               "No internet and no administrator rights are needed.\n\nThis development version is not signed.",
    "upgrade": "Innovative Office AI will be upgraded from {old} to {new}.\n\nYour documents and settings stay. "
               "Close the application first.",
    "repair": "Innovative Office AI {new} is already installed.\n\nRepair it? All program files are put back. Your "
              "documents and settings stay. Close the application first.",
}
DONE = {"install": "Innovative Office AI was installed. You find it in the Start menu.",
        "upgrade": "Innovative Office AI was upgraded.", "repair": "Innovative Office AI was repaired."}


def setup(base: Path, pins: dict[str, str | None], options: argparse.Namespace, screen: Screen, *,
          run: Callable[..., Any] = subprocess.run, runtime: Callable[[], str | None] = runtime_version) -> int:
    package = base / "package"
    target = options.target or Path(os.environ["LOCALAPPDATA"]) / "Programs" / FOLDER
    if not target.is_absolute():
        raise Refused("Give the whole path of the folder.")
    listed = read_list(package, str(pins["package"]))
    for name in ("Install.ps1", "Uninstall.ps1", "VERSION.txt"):
        check_file(package, name, listed)
    check_lengths(target, listed)
    offered = (package / "VERSION.txt").read_text(encoding="utf-8-sig").strip()
    old = installed_version(target)
    action = plan(old, offered)
    check_space(package, target)
    if not screen.confirm(QUESTIONS[action].format(target=target, old=old, new=offered)):
        return 2
    desktop = options.desktop_shortcut or (
        action == "install" and screen.choose("Also put a shortcut on the desktop?"))
    provide_runtime(base, pins.get("webview2"), run, runtime)
    print("Checking and copying the files. This takes a few minutes; please leave this window open.", flush=True)
    done = run(install_command(package, target, action, desktop, options.log), env=clean_environment(), check=False)
    if done.returncode:
        raise Refused("The setup did not finish. "
                      + ("A working copy of the program is still installed." if installed_version(target) else
                         "The program is not installed.")
                      + " Close Innovative Office AI if it is open and try again.")
    screen.tell(DONE[action])
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="InnovativeOfficeAI-Setup", description="Offline setup for this user.")
    parser.add_argument("--quiet", action="store_true", help="ask nothing and show no message box")
    parser.add_argument("--target", type=Path, help="another folder for the program")
    parser.add_argument("--desktop-shortcut", action="store_true")
    parser.add_argument("--log", type=Path, help="append what happened to this file")
    options = parser.parse_args(argv)
    screen = Screen(options.quiet)
    try:
        if sys.platform != "win32" or sys.getwindowsversion().build < OLDEST_WINDOWS:
            raise Refused("Windows 10 version 1809 or later is needed.")
        if not getattr(sys, "frozen", False):
            raise Refused("Only the built setup program can install.")
        # PyInstaller's folder for libraries must not be searched by the programs started from here.
        ctypes.windll.kernel32.SetDllDirectoryW(None)
        pins = json.loads((Path(getattr(sys, "_MEIPASS", "")) / "pins.json").read_text(encoding="ascii"))
        return setup(Path(sys.executable).resolve().parent, pins, options, screen)
    except Refused as error:
        screen.tell(str(error), failed=True)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        screen.tell(f"The setup failed ({type(error).__name__}).", failed=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
