"""Opens the application's private storage and job service for one running instance."""

import logging
import os
import tempfile
from pathlib import Path
from typing import IO

import psutil

from core import app_settings
from core.logging_config import log_event
from core.private_dirs import ensure_private_directory
from engine import assistant_views, ocr_views, pdf_views, protection_views, translate_views
from engine import views as engine_views
from engine.assistant_history import History
from engine.assistant_service import AssistantService
from engine.detect import Engine, detect
from engine.editor import remove_unused_profiles
from engine.ocr import application_folder
from engine.ocr_service import OcrService
from engine.pdf_service import PdfService
from engine.protection_setup import ProtectionSetup
from engine.service import EngineService
from engine.translate_service import TranslateService
from ioai_launcher.profile_dirs import try_lock
from ioai_launcher.run_temp import remove_editor_leftovers
from jobs import database, views
from jobs.kinds import database_backup_kind
from jobs.manager import JobManager, default_process_workers
from jobs.parser_boundary import ParserBoundary

logger = logging.getLogger("ioai.storage")


def assistant_folder(data_directory: Path) -> Path:
    """The optional AI add-on: beside the program, else in the data folder. Its files are checked against pinned
    hashes wherever they are. A source run may point at a developer's copy.
    """
    program = application_folder()
    # The Standard model's folder is the base; the Lite add-on sits beside it as "assistant-models-lite". Either one
    # alone is a valid install.
    if program is not None and any((program / name).is_dir() for name in ("assistant-models", "assistant-models-lite")):
        return program / "assistant-models"
    developer = os.environ.get("IOAI_ASSISTANT_DIR") if program is None else None
    return Path(developer) if developer else data_directory / "assistant-models"


class InstanceRunning(RuntimeError):
    pass


class Storage:
    """Only these named subfolders are restricted; the chosen data folder itself is never modified."""

    def __init__(self, data_directory: Path, engine: Engine | None = None) -> None:
        self.data_directory = data_directory
        # Detected at open() unless the caller provides one (tests).
        self.engine = engine
        self.manager: JobManager | None = None
        self._lock_handle: IO[bytes] | None = None
        self._previous_tempdir: str | None = None
        self._opened = False

    def open(self) -> JobManager:
        """Raises InstanceRunning, PrivateDirectoryError, StorageError or OSError. Call close() in all cases."""
        self.data_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        # One instance per data folder: recovery must never act on another instance's running jobs.
        handle = (self.data_directory / "instance.lock").open("a+b")
        if not try_lock(handle):
            handle.close()
            raise InstanceRunning
        self._lock_handle = handle
        if left := remove_editor_leftovers(self.data_directory / "tmp"):
            log_event(logger, "editor_leftovers_removed", count=left)
        folders = {
            name: ensure_private_directory(self.data_directory / name, check_contents=True)
            for name in ("db", "tmp", "backups")
        }
        self._previous_tempdir = tempfile.tempdir
        tempfile.tempdir = str(folders["tmp"])
        self._opened = True
        path = database.open_database(folders["db"])
        self.engine = self.engine or detect()
        # Holds one new profile per editor launch; the application creates each one itself.
        profiles = ensure_private_directory(self.data_directory / "editor-profiles")
        remove_unused_profiles(profiles)
        # Working copies hold recovery data, so they live beside (not inside) the folder that is emptied at start.
        workcopies = ensure_private_directory(self.data_directory / "workcopies")
        service = EngineService(self.engine, profiles, folders["tmp"], workcopy_root=workcopies)
        service.workcopies.prune_clean(app_settings.load(self.data_directory).retention_hours * 3600)
        # One boundary, so the container is verified at most once for each kind of parser.
        boundary = ParserBoundary(folders["tmp"])
        pdf = PdfService(folders["tmp"], boundary)
        # Language data shipped in a packaged build, or added to the data folder. Each file is checked against a pinned
        # hash before use.
        languages = (application_folder() or self.data_directory) / "language-data"
        ocr = OcrService(folders["tmp"], languages, boundary)
        # The optional translation add-on, in the same places. Every model file is checked against a pinned hash.
        models = application_folder()
        if models is None or not (models / "translation-models").is_dir():
            models = self.data_directory
        translator = TranslateService(folders["tmp"], models / "translation-models")
        protection = ProtectionSetup(self.engine, service.network_guard)
        assistant = AssistantService(
            folders["tmp"], assistant_folder(self.data_directory),
            History(self.data_directory / "assistant-history"), boundary,
        )
        manager = JobManager(
            [
                database_backup_kind(path, folders["backups"]), service.create_kind(),
                service.generate_kind(), pdf.job_kind(), ocr.job_kind(),
                translator.job_kind(), protection.job_kind(),
                assistant.job_kind(),
            ],
            folders["tmp"],
            process_workers=default_process_workers(psutil.virtual_memory().total),
        )
        manager.start()
        self.manager = manager
        views.set_manager(manager)
        engine_views.set_service(service)
        pdf_views.set_pdf_service(pdf)
        ocr_views.set_ocr_service(ocr)
        translate_views.set_translate_service(translator)
        assistant_views.set_assistant_service(assistant)
        protection_views.set_protection_setup(protection)
        log_event(logger, f"engine_{self.engine.state}")
        return manager

    def close(self, timeout: float = 10.0) -> bool:
        """Idempotent. False if a job did not stop in time."""
        clean = True
        from engine.mac_live import shutdown

        shutdown()
        views.set_manager(None)
        engine_views.set_service(None)
        pdf_views.set_pdf_service(None)
        ocr_views.set_ocr_service(None)
        translate_views.set_translate_service(None)
        assistant_views.set_assistant_service(None)
        protection_views.set_protection_setup(None)
        if self.manager is not None:
            clean = self.manager.stop(timeout)
            self.manager = None
            if not clean:
                log_event(logger, "jobs_stop_incomplete", logging.ERROR)
        if self._opened:
            self._opened = False
            tempfile.tempdir = self._previous_tempdir
            database.configure(None)
        if self._lock_handle is not None:
            self._lock_handle.close()
            self._lock_handle = None
        return clean
