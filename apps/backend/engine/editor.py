"""The native LibreOffice editor: its own window, with a fresh hardened profile for every launch.

Review findings J1 and J2 were reproduced with a shared profile: LibreOffice's instance pipe has a stable
name, other accounts may open it read-only (measured access list), and a silent read-only client stopped a
later document from opening. With a new randomly named profile per launch, no launch ever hands over to an
existing instance, its pipe name cannot be known in advance, and nothing planted or weakened in an earlier
session is carried over (J6, J7). The cost: LibreOffice preferences are not kept between launches.
"""

import contextlib
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import psutil

from core.private_dirs import PrivateDirectoryError, ensure_private_directory
from engine.detect import Engine
from engine.profile import EDITOR_SETTINGS, write_hardened_profile
from engine.profile_template import seed
from jobs.registry import JobFailed

logger = logging.getLogger("ioai.editor")

_WORK_PATH = "/org.openoffice.Office.Paths/Paths/org.openoffice.Office.Paths:NamedPath['Work']"
_PROFILE_NAME = re.compile(r"editor-[0-9a-f]{32}")
# The launcher process stays while the editor runs; an immediate exit means nothing was opened.
START_CHECK_SECONDS = 1.0
_BLOCKED_ENVIRONMENT = ("PYTHON", "URE_", "UNO_", "SAL_", "WEBVIEW2_")

# Editors started by this process, kept until they have exited so that they are reaped and cleaned up.
_editors: list[tuple[subprocess.Popen[bytes], Path]] = []
_restricted: list[tuple[Any, Path]] = []
# Creating a profile, starting LibreOffice on it and cleaning up old profiles must not interleave: a profile that
# no process names yet looks unused, and deleting it would make LibreOffice build a default, unhardened one (L1).
_launch_lock = threading.Lock()


def editor_environment() -> dict[str, str]:
    """The user's environment without variables that change which Python code or profile is loaded."""
    return {name: value for name, value in os.environ.items() if not name.upper().startswith(_BLOCKED_ENVIRONMENT)}


def editor_command(engine: Engine, profile: Path, document: Path, input_filter: str | None = None) -> list[str]:
    # An absolute path starts with a drive letter, so it cannot be read as an option.
    # No `--norestore`: with it LibreOffice never starts its AutoRecovery service, so unsaved work could not be
    # recovered after a crash (measured 2026-12-07). Every launch has a new, empty profile, so there is never
    # anything for a start-up recovery dialog to offer.
    command = [str(engine.soffice), f"-env:UserInstallation={profile.as_uri()}", "--nologo"]
    if input_filter is not None:
        # Forces the format that was validated, so that LibreOffice does not choose another from the content.
        command.append(f"--infilter={input_filter}")
    return [*command, str(document)]


def _document_in_use(document: Path) -> bool:
    needle = str(document).lower()
    for process in psutil.process_iter(["cmdline"]):
        if needle in " ".join(process.info["cmdline"] or []).lower():
            return True
    return False


def _remove_stale_lock(document: Path) -> None:
    """LibreOffice leaves `.~lock.<name>#` next to a document when it is ended without closing it (a crash, or the
    machine switched off). Opening the working copy again would then ask whether to open it read-only. If no editor
    holds this working copy any more, the lock is only a leftover: it is removed (only this exact name, in the
    private working folder, never a link)."""
    lock = document.parent / f".~lock.{document.name}#"
    if lock.is_file() and not lock.is_symlink() and not _document_in_use(document):
        with contextlib.suppress(OSError):
            lock.unlink()


def _in_use(profile: Path) -> bool:
    needle = profile.as_uri().lower()
    for process in psutil.process_iter(["cmdline"]):
        if needle in " ".join(process.info["cmdline"] or []).lower():
            return True
    return False


# Crash recovery (review L2). LibreOffice keeps its recovery copies in the profile (`user/backup`, and a recovery
# list in its settings). A profile that holds any is moved to a private sibling folder instead of being deleted, so
# the next launch no longer destroys unsaved work. Not verified end to end: automation could not make LibreOffice
# write recovery data, so the tests use stand-in files at the documented locations.
MAX_PRESERVED_PROFILES = 10
MAX_PRESERVED_BYTES = 512 * 1024 * 1024
MAX_PRESERVED_DAYS = 30
_RECOVERY_LIST = b"Office.Recovery/RecoveryList"
_MAX_SETTINGS_READ = 4 * 1024 * 1024


def recovery_root_for(profiles_root: Path) -> Path:
    return profiles_root.with_name(profiles_root.name + "-recoverable")


def _has_restorable_copy(profile: Path) -> bool:
    backup = profile / "user" / "backup"
    try:
        return backup.is_dir() and not backup.is_symlink() and not backup.is_junction() and any(
            entry.suffix.lower() != ".bak" for entry in backup.iterdir()
        )
    except OSError:
        return True


def _has_recovery_data(profile: Path) -> bool:
    try:
        # A `.bak` file is the previous version LibreOffice keeps after an ordinary, completed save. It is not unsaved
        # work; counting it kept every cleanly closed profile and could push real recovery sets past the limit.
        if _has_restorable_copy(profile):
            return True
        settings = profile / "user" / "registrymodifications.xcu"
        if settings.is_file() and not settings.is_symlink():
            with settings.open("rb") as handle:
                return _RECOVERY_LIST in handle.read(_MAX_SETTINGS_READ)
    except OSError:
        # If it cannot be examined, treat it as holding data: never delete what could not be looked at.
        return True
    return False


def _size(folder: Path) -> int:
    total = 0
    for entry in folder.rglob("*"):
        try:
            if entry.is_file() and not entry.is_symlink():
                total += entry.stat().st_size
        except OSError:
            continue
    return total


def _prune_preserved(recovery_root: Path) -> None:
    """Oldest first, only beyond the bounds, and NEVER the newest set (review M7: a single large set must survive).

    Age is measured from when a set was preserved. Sets older than MAX_PRESERVED_DAYS go, so that copies of
    documents are not kept for ever (data minimisation).
    """
    # Sets with no copy to restore (only a recovery list) go before any set that holds one, so they cannot push real
    # unsaved work past the limits.
    sets = sorted(
        (entry for entry in recovery_root.iterdir() if entry.is_dir() and not entry.is_symlink()),
        key=lambda entry: (_has_restorable_copy(entry), entry.stat().st_mtime),
    )
    sizes = {entry: _size(entry) for entry in sets}
    cutoff = time.time() - MAX_PRESERVED_DAYS * 86400
    while len(sets) > 1 and (
        len(sets) > MAX_PRESERVED_PROFILES
        or sum(sizes[e] for e in sets) > MAX_PRESERVED_BYTES
        or any(entry.stat().st_mtime < cutoff for entry in sets[:-1])
    ):
        expired = [entry for entry in sets[:-1] if entry.stat().st_mtime < cutoff]
        oldest = expired[0] if expired else sets[0]
        sets.remove(oldest)
        logger.warning("recovery_set_pruned")
        shutil.rmtree(oldest, ignore_errors=True)


def _preserve(profile: Path, recovery_root: Path) -> bool:
    """Moves the profile (never copies through links). False if it could not be preserved: then it is kept."""
    try:
        ensure_private_directory(recovery_root)
        target = recovery_root / profile.name
        if target.exists():
            return False
        profile.rename(target)
        # A move keeps the profile's own (launch-time) modification time; the age that matters is "preserved now".
        os.utime(target, None)
        _prune_preserved(recovery_root)
    except (OSError, PrivateDirectoryError):
        logger.error("recovery_preserve_failed")
        return False
    logger.info("recovery_set_preserved")
    return True


def remove_unused_profiles(root: Path) -> int:
    """Deletes profiles no running LibreOffice refers to, except those holding recovery data (those are preserved).

    Only folders this module named; never links. Returns how many were deleted.
    """
    if not root.is_dir():
        return 0
    with _launch_lock:
        return _remove_unused(root)


def _idle_profiles(root: Path) -> list[Path]:
    """Profiles this module named that no running LibreOffice refers to. Never links."""
    started = {profile.name for process, profile in _editors if process.poll() is None}
    started |= {profile.name for editor, profile in _restricted if editor.poll() is None}
    return [
        entry for entry in root.iterdir()
        if _PROFILE_NAME.fullmatch(entry.name) and not entry.is_symlink() and not entry.is_junction()
        and entry.name not in started and entry.is_dir() and not _in_use(entry)
    ]


def removable_profiles(root: Path) -> list[Path]:
    """What `remove_unused_profiles` would delete: idle profiles without recovery data."""
    if not root.is_dir():
        return []
    with _launch_lock:
        return [entry for entry in _idle_profiles(root) if not _has_recovery_data(entry)]


def _remove_unused(root: Path) -> int:
    removed = 0
    for entry in _idle_profiles(root):
        if _has_recovery_data(entry):
            # Preserved, or, if that fails, left where it is: never deleted while it may hold unsaved work.
            _preserve(entry, recovery_root_for(root))
            continue
        shutil.rmtree(entry, ignore_errors=True)
        removed += not entry.exists()
    return removed


def launch_editor(
    engine: Engine, profiles_root: Path, document: Path, input_filter: str | None = None
) -> None:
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
            seed(profiles_root.with_name("engine-template"), engine.version, profile)
            write_hardened_profile(profile)
            process: subprocess.Popen[bytes] = subprocess.Popen(  # noqa: S603 - detected program, validated path
                editor_command(engine, profile, document, input_filter), env=editor_environment(), cwd=str(profile),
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


# The memory the visible editor may use. A document can ask for more; the job ends the process instead of the machine.
EDITOR_MEMORY_LIMIT = 3 * 1024 * 1024 * 1024
_WORKING_FOLDER = re.compile(r"session-[0-9a-f]{32}")


def launch_restricted_editor(
    engine: Engine, profiles_root: Path, document: Path, input_filter: str | None = None, hidden: bool = False
) -> None:
    """Opens a working copy in LibreOffice's own window, started with a restricted token (ADR 0005, D3).

    `document` must be the editable copy inside a session folder (`session-<id>/working/<name>`): the editor is
    granted that one folder and its own profile, and nothing else, so it can neither read the user's original nor
    write anywhere the user did not choose to save back. There is no fall-back to an unrestricted editor: if the
    restricted start fails the document is not opened. Like `launch_editor` it is not tied to this application's
    lifetime, so unsaved work survives closing the application. `hidden` starts its first window hidden: the embedded
    editor (ADR 0009) is shown only once it lies inside the application window.
    """
    from engine import isolation

    if engine.state != "available" or engine.program is None:
        raise JobFailed("engine_unavailable")
    working = document.parent
    if working.name != "working" or not _WORKING_FOLDER.fullmatch(working.parent.name):
        # Only a private working copy is ever opened by the restricted launcher.
        raise JobFailed("editor_not_started")
    with _launch_lock:
        _remove_stale_lock(document)
        _editors[:] = [(process, profile) for process, profile in _editors if process.poll() is None]
        _restricted[:] = [(editor, profile) for editor, profile in _restricted if editor.poll() is None]
        if profiles_root.is_dir():
            _remove_unused(profiles_root)
        profile = profiles_root / f"editor-{secrets.token_hex(16)}"
        try:
            profile.mkdir()
            seed(profiles_root.with_name("engine-template"), engine.version, profile)
            # File dialogs start in the private working folder: the editor can reach nothing else (Desktop and
            # Documents are refused to it), so a dialog that started there would only show "access is denied".
            write_hardened_profile(profile, (*EDITOR_SETTINGS, (_WORK_PATH, "WritePath", working.as_uri())))
            command = editor_command(engine, profile, document, input_filter)[1:]
            editor = isolation.start_visible_editor(
                engine.program, command, profile, working, EDITOR_MEMORY_LIMIT, hidden=hidden
            )
        except (OSError, isolation.IsolationError) as error:
            raise JobFailed("editor_not_started") from error
        _restricted.append((editor, profile))
    deadline = time.monotonic() + START_CHECK_SECONDS
    while time.monotonic() < deadline:
        # `poll` does not report the exit code 81 (LibreOffice asking to be started again) while a restart is left.
        if editor.poll() is not None:
            raise JobFailed("editor_not_started")
        time.sleep(0.05)


def launch_embedded_editor(engine: Engine, profiles_root: Path, working: Path) -> tuple[Any, Any]:
    """A restricted editor with no window and no document, driven through its in-process agent (ADR 0009).

    Same token, folders, limits and profile hardening as `launch_restricted_editor`. It starts `--invisible`, so no
    window exists until the agent loads a document hidden; the host then places the window before it is shown. It is
    given no `--accept`: there is no UNO endpoint. The agent's channel is anonymous and LibreOffice's instance pipe is
    locked as soon as it appears (see `engine/embed/agent.py`). Returns the editor and its agent.
    """
    from engine import isolation
    from engine.embed.agent import AgentError, EditorAgent, profile_additions, settle_seconds_for

    if engine.state != "available" or engine.program is None:
        raise JobFailed("engine_unavailable")
    if working.name != "working" or not _WORKING_FOLDER.fullmatch(working.parent.name):
        raise JobFailed("editor_not_started")
    with _launch_lock:
        _restricted[:] = [(editor, profile) for editor, profile in _restricted if editor.poll() is None]
        if profiles_root.is_dir():
            _remove_unused(profiles_root)
        profile = profiles_root / f"editor-{secrets.token_hex(16)}"
        agent: EditorAgent | None = None
        try:
            profile.mkdir()
            seeded = seed(profiles_root.with_name("engine-template"), engine.version, profile)
            write_hardened_profile(profile, (*EDITOR_SETTINGS, (_WORK_PATH, "WritePath", working.as_uri())))
            # No `--norestore`: AutoRecovery must run (see editor_command).
            arguments = profile_additions(profile, engine.program, [
                f"-env:UserInstallation={profile.as_uri()}", "--nologo", "--invisible", "--nodefault", "--nolockcheck",
            ])
            agent = EditorAgent(profile, working, settle_seconds=settle_seconds_for(seeded))
            editor = isolation.start_visible_editor(
                engine.program, arguments, profile, working, EDITOR_MEMORY_LIMIT, before_resume=agent.attach,
                # The agent is imported by name from the profile folder: by path, LibreOffice's Python loader needs
                # to examine the folders above it, which the restricted token may not (measured 2026-12-17).
                extra_environment={"PYTHONPATH": str(profile)},
            )
        except (OSError, AgentError, isolation.IsolationError) as error:
            if agent is not None:
                agent.close()
            raise JobFailed("editor_not_started") from error
        _restricted.append((editor, profile))
    return editor, agent
