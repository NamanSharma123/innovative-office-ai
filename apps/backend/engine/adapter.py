"""Supervised engine operations and the native editor launch."""

import os
import secrets
import subprocess
import threading
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from engine.detect import Engine
from engine.profile import write_hardened_profile
from jobs.process_runner import clean_environment, run_worker
from jobs.registry import JobFailed

WORKER = Path(__file__).resolve().parent / "uno_worker.py"
ENGINE_MEMORY_LIMIT = 1536 * 1024 * 1024
ENGINE_PROCESS_LIMIT = 16
EXTENSIONS = {"writer": ".docx", "sheets": ".xlsx", "slides": ".pptx"}
_MAIN_PARTS = {"writer": "word/document.xml", "sheets": "xl/workbook.xml", "slides": "ppt/presentation.xml"}
MAX_OUTPUT_BYTES = 32 * 1024 * 1024

# One engine at a time: each instance uses a few hundred megabytes.
_engine_slot = threading.Lock()


def check_package(path: Path, document_type: str) -> None:
    """A check independent of LibreOffice that the output is the expected Office package."""
    try:
        if not 0 < path.stat().st_size <= MAX_OUTPUT_BYTES:
            raise JobFailed("output_invalid")
        with zipfile.ZipFile(path) as package:
            names = set(package.namelist())
            if package.testzip() is not None:
                raise JobFailed("output_invalid")
    except (OSError, zipfile.BadZipFile) as error:
        raise JobFailed("output_invalid") from error
    if not {"[Content_Types].xml", _MAIN_PARTS[document_type]} <= names:
        raise JobFailed("output_invalid")


def create_blank_document(
    engine: Engine,
    document_type: str,
    workdir: Path,
    job_id: str,
    stop: threading.Event,
    deadline: float,
    report: Callable[[int], None],
) -> tuple[Path, dict[str, Any]]:
    """Creates and verifies a new blank document inside the private `workdir`.

    Each operation gets its own new profile, so no profile is ever shared between engine instances.
    The whole engine process tree has ended when this returns or raises.
    """
    if engine.state != "available":
        raise JobFailed("engine_unavailable")
    while not _engine_slot.acquire(timeout=0.05):
        if stop.is_set() or time.monotonic() >= deadline:
            raise JobFailed("engine_busy")
    try:
        profile = write_hardened_profile(workdir / "profile")
        output = workdir / ("new" + EXTENSIONS[document_type])
        params = {
            "type": document_type,
            "soffice": str(engine.soffice),
            "profile_url": profile.as_uri(),
            # Unpredictable and short-lived. Same-user processes can still see it (T-12).
            "pipe": "ioai-" + secrets.token_hex(24),
            "output": str(output),
        }
        # Not -I: LibreOffice's interpreter locates `uno` through variables its launcher sets itself.
        command = [str(engine.python), "-s", "-P", "-B", str(WORKER)]
        timings = run_worker(
            command, clean_environment(workdir), workdir, {"params": params}, ENGINE_MEMORY_LIMIT,
            ENGINE_PROCESS_LIMIT, stop, deadline, report,
        )
        check_package(output, document_type)
        return output, timings
    finally:
        _engine_slot.release()


def editor_environment() -> dict[str, str]:
    """The user's environment without variables that change which Python code or profile is loaded."""
    blocked = ("PYTHON", "URE_", "UNO_", "SAL_", "WEBVIEW2_")
    return {name: value for name, value in os.environ.items() if not name.upper().startswith(blocked)}


def editor_command(engine: Engine, profile: Path, document: Path) -> list[str]:
    # An absolute path starts with a drive letter, so it cannot be read as an option.
    return [str(engine.soffice), f"-env:UserInstallation={profile.as_uri()}", "--norestore", "--nologo", str(document)]


# Handles of editors started by this process, kept until they have exited so that they are reaped.
_editors: list[subprocess.Popen[bytes]] = []


def launch_editor(engine: Engine, profile: Path, document: Path) -> None:
    """Opens the document in LibreOffice's own window. It is not embedded in this application.

    The editor is deliberately not tied to this application's lifetime: closing the application must not
    discard the user's unsaved work.
    """
    if engine.state != "available":
        raise JobFailed("engine_unavailable")
    # A running editor holds this lock file and rewrites its settings on exit.
    if not (profile / ".lock").exists():
        write_hardened_profile(profile)
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    _editors[:] = [process for process in _editors if process.poll() is None]
    try:
        process: subprocess.Popen[bytes] = subprocess.Popen(  # noqa: S603 - detected program, validated path
            editor_command(engine, profile, document), env=editor_environment(), cwd=str(profile),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, creationflags=flags,
        )
    except OSError as error:
        raise JobFailed("editor_not_started") from error
    _editors.append(process)
