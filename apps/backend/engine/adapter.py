"""Supervised headless engine operations. The visible editor is in engine.editor."""

import secrets
import threading
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from engine.detect import Engine
from engine.generate import check_generated
from engine.profile import write_hardened_profile
from engine.profile_template import capture, seed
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
    content: dict[str, object] | None = None,
    template_root: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Creates and verifies a new document inside the private `workdir`: blank, or holding `content` (Writer only).

    Each operation gets its own new profile, so no profile is ever shared between engine instances.
    The whole engine process tree has ended when this returns or raises.
    """
    if engine.state != "available":
        raise JobFailed("engine_unavailable")
    while not _engine_slot.acquire(timeout=0.05):
        if stop.is_set() or time.monotonic() >= deadline:
            raise JobFailed("engine_busy")
    try:
        seeded = seed(template_root, engine.version, workdir / "profile")
        profile = write_hardened_profile(workdir / "profile")
        output = workdir / ("new" + EXTENSIONS[document_type])
        params: dict[str, object] = {
            "type": document_type,
            "soffice": str(engine.soffice),
            "profile_url": profile.as_uri(),
            # Unpredictable and short-lived. Same-user processes can still see it (T-12).
            "pipe": "ioai-" + secrets.token_hex(24),
            "output": str(output),
        }
        if content is not None:
            if document_type != "writer":
                raise JobFailed("output_invalid")
            # Sent on the worker's standard input, never on a command line.
            params["content"] = content
        # Not -I: LibreOffice's interpreter locates `uno` through variables its launcher sets itself.
        command = [str(engine.python), "-s", "-P", "-B", str(WORKER)]
        timings = run_worker(
            command, clean_environment(workdir), workdir, {"params": params}, ENGINE_MEMORY_LIMIT,
            ENGINE_PROCESS_LIMIT, stop, deadline, report,
        )
        check_package(output, document_type)
        if content is not None:
            check_generated(output, content)
        elif not seeded:
            # The engine has ended and only ever made a blank document with this profile.
            capture(template_root, engine.version, profile)
        return output, timings
    finally:
        _engine_slot.release()
