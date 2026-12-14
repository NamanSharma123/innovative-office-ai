"""Supervised headless engine operations. The visible editor is in engine.editor."""

import secrets
import sys
import threading
import time
import zipfile
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from core.private_dirs import ensure_private_directory
from engine import isolation
from engine.detect import Engine
from engine.generate import check_generated
from engine.profile import write_hardened_profile
from engine.profile_template import capture, seed
from engine.uno_worker import engine_arguments
from jobs.process_runner import clean_environment, remove_workdir, run_worker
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


@contextmanager
def _client_folder(root: Path) -> Generator[Path]:
    folder = ensure_private_directory(root / f"job-client-{secrets.token_hex(8)}")
    try:
        yield folder
    finally:
        remove_workdir(folder)


def _build_template(engine: Engine, template_root: Path, root: Path, stop: threading.Event, deadline: float) -> None:
    """Makes the profile template in a run of its own that only ever creates a blank document.

    Never from a restricted engine that has handled content: what an engine writes must not reach the visible editor.
    """
    with _client_folder(root) as folder:
        profile = write_hardened_profile(folder / "profile")
        params: dict[str, object] = {
            "type": "writer", "soffice": str(engine.soffice), "profile_url": profile.as_uri(),
            "pipe": "ioai-" + secrets.token_hex(24), "output": str(folder / "template.docx"),
        }
        run_worker(
            [str(engine.python), "-s", "-P", "-B", str(WORKER)], clean_environment(folder), folder, {"params": params},
            ENGINE_MEMORY_LIMIT, ENGINE_PROCESS_LIMIT, stop, deadline, lambda _: None,
        )
        capture(template_root, engine.version, profile)


@contextmanager
def _engine_for(engine: Engine, workdir: Path, params: dict[str, object]) -> Generator[None]:
    """On Windows LibreOffice is started here, restricted to the work folder (ADR 0005), and the worker attaches.

    A restricted start that fails stops the operation: there is no fall-back to an unrestricted engine.
    """
    if sys.platform != "win32":
        yield
        return
    if engine.program is None:
        raise JobFailed("engine_unavailable")
    params["attach"] = True
    arguments = engine_arguments(str(params["profile_url"]), str(params["pipe"]))
    try:
        with isolation.supervised_engine(engine.program, arguments, workdir, ENGINE_MEMORY_LIMIT):
            yield
    except isolation.IsolationError as error:
        raise JobFailed("engine_stopped") from error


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
        if not seeded and template_root is not None:
            _build_template(engine, template_root, workdir.parent, stop, deadline)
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
        # The unrestricted client has its own folder: the engine must not be able to put anything where it loads from.
        with _client_folder(workdir.parent) as client, _engine_for(engine, workdir, params):
            timings = run_worker(
                command, clean_environment(client), client, {"params": params}, ENGINE_MEMORY_LIMIT,
                ENGINE_PROCESS_LIMIT, stop, deadline, report,
            )
        check_package(output, document_type)
        if content is not None:
            check_generated(output, content)
        return output, timings
    finally:
        _engine_slot.release()


def export_pdf(
    engine: Engine,
    source: Path,
    input_filter: str,
    workdir: Path,
    stop: threading.Event,
    deadline: float,
    template_root: Path,
) -> Path:
    """Exports `source`, a validated file already inside the private `workdir`, to a PDF beside it.

    Same engine as for new documents: headless, restricted to `workdir`, its own profile, no macros, no link updates.
    """
    if engine.state != "available":
        raise JobFailed("engine_unavailable")
    while not _engine_slot.acquire(timeout=0.05):
        if stop.is_set() or time.monotonic() >= deadline:
            raise JobFailed("engine_busy")
    try:
        profile = workdir / "profile"
        if not seed(template_root, engine.version, profile):
            _build_template(engine, template_root, workdir.parent, stop, deadline)
            seed(template_root, engine.version, profile)
        write_hardened_profile(profile)
        output = workdir / "export.pdf"
        params: dict[str, object] = {
            "soffice": str(engine.soffice), "profile_url": profile.as_uri(),
            "pipe": "ioai-" + secrets.token_hex(24), "input": str(source), "input_filter": input_filter,
            "output": str(output),
        }
        command = [str(engine.python), "-s", "-P", "-B", str(WORKER)]
        with _client_folder(workdir.parent) as client, _engine_for(engine, workdir, params):
            run_worker(
                command, clean_environment(client), client, {"params": params}, ENGINE_MEMORY_LIMIT,
                ENGINE_PROCESS_LIMIT, stop, deadline, lambda _: None,
            )
        try:
            with output.open("rb") as handle:
                head = handle.read(5)
            if head != b"%PDF-" or output.stat().st_size > MAX_OUTPUT_BYTES:
                raise JobFailed("output_invalid")
        except OSError as error:
            raise JobFailed("output_invalid") from error
        return output
    finally:
        _engine_slot.release()

