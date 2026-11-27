"""Opens the application's private storage and job service for one running instance."""

import logging
import tempfile
from pathlib import Path
from typing import IO

import psutil

from core.logging_config import log_event
from core.private_dirs import ensure_private_directory
from ioai_launcher.profile_dirs import try_lock
from jobs import database, views
from jobs.kinds import database_backup_kind
from jobs.manager import JobManager, default_process_workers

logger = logging.getLogger("ioai.storage")


class InstanceRunning(RuntimeError):
    pass


class Storage:
    """Only these named subfolders are restricted; the chosen data folder itself is never modified."""

    def __init__(self, data_directory: Path) -> None:
        self.data_directory = data_directory
        self.manager: JobManager | None = None
        self._lock_handle: IO[bytes] | None = None
        self._previous_tempdir: str | None = None
        self._opened = False

    def open(self) -> JobManager:
        """Raises InstanceRunning, PrivateDirectoryError, StorageError or OSError. Call close() in all cases."""
        self.data_directory.mkdir(parents=True, exist_ok=True)
        # One instance per data folder: recovery must never act on another instance's running jobs.
        handle = (self.data_directory / "instance.lock").open("a+b")
        if not try_lock(handle):
            handle.close()
            raise InstanceRunning
        self._lock_handle = handle
        folders = {
            name: ensure_private_directory(self.data_directory / name, check_contents=True)
            for name in ("db", "tmp", "backups")
        }
        self._previous_tempdir = tempfile.tempdir
        tempfile.tempdir = str(folders["tmp"])
        self._opened = True
        path = database.open_database(folders["db"])
        manager = JobManager(
            [database_backup_kind(path, folders["backups"])],
            folders["tmp"],
            process_workers=default_process_workers(psutil.virtual_memory().total),
        )
        manager.start()
        self.manager = manager
        views.set_manager(manager)
        return manager

    def close(self, timeout: float = 10.0) -> bool:
        """Idempotent. False if a job did not stop in time."""
        clean = True
        views.set_manager(None)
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
