"""Work that the first document would otherwise wait for, done quietly after the first screen."""

import logging
import subprocess
import threading

from core.logging_config import log_event

SECONDS = 3  # after the first screen, so that it does not slow it down
logger = logging.getLogger("ioai.launcher")
finished = threading.Event()
_begun = threading.Lock()


def check() -> None:
    """Checks the office engine's files. Starts nothing; opening a document repeats what is needed."""
    from engine import mac_documents

    try:
        if mac_documents.available():
            mac_documents.ensure_engine(mac_documents.paths()[1])
    except (OSError, ValueError, subprocess.SubprocessError):
        log_event(logger, "engine_not_prepared", logging.WARNING)
    finally:
        finished.set()


def later() -> None:
    """Once per launch, however often the page is loaded."""
    if _begun.acquire(blocking=False):
        timer = threading.Timer(SECONDS, check)
        timer.daemon = True
        timer.start()
