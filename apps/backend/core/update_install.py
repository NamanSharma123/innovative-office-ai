"""Installing a verified offline update after the application has been closed.

The signed package holds one file: the release archive. Everything is verified again immediately before use, the archive
is unpacked beside it, and the installer of the CURRENT installation (not one from the package) replaces the program
once this process has ended. That installer restores the old copy if anything fails.

Limit: the unpacked files wait in the user's own data folder until the application is closed. Someone who can change
them there can equally change a per-user installation directly, so this adds no new privilege, but the signature does
not protect that interval. That holds only without administrator rights, so an elevated program refuses to install.
"""

import base64
import os
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

from core import offline, signed
from core.signed import SignedError
from core.updates import Manifest, verify_files, verify_manifest
from engine.netguard import system_directory

MARKER = ".ioai-installed"
INSTALLER = "Install.ps1"
LOG_NAME = "update.log"
MAX_UNPACKED_BYTES = 4 * 1024**3
_scheduled: str | None = None


def installed_root() -> Path | None:
    """The folder the running program was installed into, or None (run from source, or copied by hand)."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    root = Path(sys.executable).resolve().parent.parent
    return root if (root / MARKER).is_file() and (root / INSTALLER).is_file() else None


def elevated() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def scheduled() -> str | None:
    return _scheduled


def ready_update(data: Path, version: str) -> Manifest:
    """The kept update, checked as on import: signature, still newer than this program, files unchanged."""
    folder = data / "offline" / "updates"
    try:
        content = (folder / ("update" + offline.MANIFEST_SUFFIX)).read_bytes()
    except OSError as error:
        raise SignedError("no_update") from error
    # An older manifest put back in place of the accepted one is refused.
    accepted = offline._read_state(data).get("update_sequence", 0)
    if type(accepted) is not int:
        raise SignedError("malformed")
    manifest = verify_manifest(content, kind="update", installed_version=version, highest_sequence=accepted - 1)
    if len(manifest.files) != 1 or not manifest.files[0][0].lower().endswith(".zip"):
        raise SignedError("not_installable")
    verify_files(manifest, folder / "files")
    return manifest


def unpack(archive: Path, target: Path) -> Path:
    """The package folder inside the unpacked archive."""
    shutil.rmtree(target, ignore_errors=True)
    try:
        with zipfile.ZipFile(archive) as source:
            total = sum(item.file_size for item in source.infolist())
            if total > MAX_UNPACKED_BYTES:
                raise SignedError("package_too_large")
            target.parent.mkdir(parents=True, exist_ok=True)
            if total > shutil.disk_usage(target.parent).free - 512 * 1024**2:
                raise SignedError("not_enough_space")
            source.extractall(target)  # noqa: S202 - signed by the vendor; zipfile also drops ".." and drive parts
    except zipfile.BadZipFile as error:
        raise SignedError("not_installable") from error
    folders = list(target.iterdir())
    package = folders[0] if len(folders) == 1 else target
    if not ((package / "SHA256SUMS.txt").is_file() and (package / "app" / "InnovativeOfficeAI.exe").is_file()):
        shutil.rmtree(target, ignore_errors=True)
        raise SignedError("not_installable")
    return package


def _quoted(path: Path) -> str:
    # PowerShell also treats typographic quotes as string delimiters, so every one of them is doubled.
    text = str(path)
    for quote in ("'", "\u2018", "\u2019", "\u201a", "\u201b"):
        text = text.replace(quote, quote * 2)
    return f"'{text}'"


def updater_script(process_id: int, root: Path, package: Path, unpacked: Path, log: Path) -> str:
    return (
        f"try {{ Wait-Process -Id {int(process_id)} -ErrorAction Stop }} catch {{}}\n"
        "Start-Sleep -Seconds 3\n"
        f"try {{ & {_quoted(root / INSTALLER)} -Source {_quoted(package)} -Target {_quoted(root)} -Upgrade "
        f"-NoShortcut -LogFile {_quoted(log)} }}\n"
        f"finally {{ Remove-Item -LiteralPath {_quoted(unpacked)} -Recurse -Force -ErrorAction SilentlyContinue }}\n"
    )


def launch(script: str) -> None:
    """A hidden PowerShell that outlives this process, with this process's rights."""
    system = Path(system_directory()) / "System32"
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(  # noqa: S603 - fixed program, argument list, no shell
        [str(system / "WindowsPowerShell" / "v1.0" / "powershell.exe"), "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        cwd=str(system), close_fds=True, creationflags=flags,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def schedule(data: Path, version: str, *, launcher: Callable[[str], None] = launch) -> str:
    """Prepares the update to install when this process ends. Returns its version."""
    global _scheduled
    root = installed_root()
    if root is None:
        raise SignedError("not_installed_copy")
    if _scheduled is not None:
        return _scheduled
    # With administrator rights the installer would delete folders that an ordinary program can redirect.
    if elevated():
        raise SignedError("elevated")
    if not signed.TRUSTED_KEYS:
        raise SignedError("unknown_key")
    manifest = ready_update(data, version)
    updates = data / "offline" / "updates"
    unpacked = updates / "unpacked"
    package = unpack(updates / "files" / manifest.files[0][0], unpacked)
    launcher(updater_script(os.getpid(), root, package, unpacked, data / "offline" / LOG_NAME))
    _scheduled = ".".join(str(part) for part in manifest.version)
    return _scheduled
