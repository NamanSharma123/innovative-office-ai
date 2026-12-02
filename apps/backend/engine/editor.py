"""The native LibreOffice editor: its own window, with a fresh hardened profile for every launch.

Review findings J1 and J2 were reproduced with a shared profile: LibreOffice's instance pipe has a stable
name, other accounts may open it read-only (measured access list), and a silent read-only client stopped a
later document from opening. With a new randomly named profile per launch, no launch ever hands over to an
existing instance, its pipe name cannot be known in advance, and nothing planted or weakened in an earlier
session is carried over (J6, J7). The cost: LibreOffice preferences are not kept between launches.
"""

import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

import psutil

from engine.detect import Engine
from engine.profile import write_hardened_profile
from jobs.registry import JobFailed

_PROFILE_NAME = re.compile(r"editor-[0-9a-f]{32}")
# The launcher process stays while the editor runs; an immediate exit means nothing was opened.
START_CHECK_SECONDS = 1.0
_BLOCKED_ENVIRONMENT = ("PYTHON", "URE_", "UNO_", "SAL_", "WEBVIEW2_")

# Editors started by this process, kept until they have exited so that they are reaped and cleaned up.
_editors: list[tuple[subprocess.Popen[bytes], Path]] = []
# Creating a profile, starting LibreOffice on it and cleaning up old profiles must not interleave: a profile that
# no process names yet looks unused, and deleting it would make LibreOffice build a default, unhardened one (L1).
_launch_lock = threading.Lock()


def editor_environment() -> dict[str, str]:
    """The user's environment without variables that change which Python code or profile is loaded."""
    return {name: value for name, value in os.environ.items() if not name.upper().startswith(_BLOCKED_ENVIRONMENT)}


def editor_command(engine: Engine, profile: Path, document: Path) -> list[str]:
    # An absolute path starts with a drive letter, so it cannot be read as an option.
    return [str(engine.soffice), f"-env:UserInstallation={profile.as_uri()}", "--norestore", "--nologo", str(document)]


def _in_use(profile: Path) -> bool:
    needle = profile.as_uri().lower()
    for process in psutil.process_iter(["cmdline"]):
        if needle in " ".join(process.info["cmdline"] or []).lower():
            return True
    return False


def remove_unused_profiles(root: Path) -> int:
    """Deletes profiles no running LibreOffice refers to. Only folders this module named; never links."""
    if not root.is_dir():
        return 0
    with _launch_lock:
        return _remove_unused(root)


def _remove_unused(root: Path) -> int:
    removed = 0
    started = {profile.name for process, profile in _editors if process.poll() is None}
    for entry in root.iterdir():
        if not _PROFILE_NAME.fullmatch(entry.name) or entry.is_symlink() or entry.is_junction():
            continue
        if entry.name in started:
            continue
        if entry.is_dir() and not _in_use(entry):
            shutil.rmtree(entry, ignore_errors=True)
            removed += not entry.exists()
    return removed


def launch_editor(engine: Engine, profiles_root: Path, document: Path) -> None:
    """Opens the document in LibreOffice's own window. It is not embedded in this application.

    The editor is deliberately not tied to this application's lifetime: closing the application must not
    discard the user's unsaved work. Success means the process is still running shortly after the start,
    not that a window has been seen.
    """
    if engine.state != "available":
        raise JobFailed("engine_unavailable")
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    with _launch_lock:
        _editors[:] = [(process, profile) for process, profile in _editors if process.poll() is None]
        if profiles_root.is_dir():
            _remove_unused(profiles_root)
        profile = profiles_root / f"editor-{secrets.token_hex(16)}"
        try:
            # A folder that already exists would not be ours.
            profile.mkdir()
            write_hardened_profile(profile)
            process: subprocess.Popen[bytes] = subprocess.Popen(  # noqa: S603 - detected program, validated path
                editor_command(engine, profile, document), env=editor_environment(), cwd=str(profile),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True, creationflags=flags,
            )
        except OSError as error:
            raise JobFailed("editor_not_started") from error
        _editors.append((process, profile))
    deadline = time.monotonic() + START_CHECK_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise JobFailed("editor_not_started")
        time.sleep(0.05)
