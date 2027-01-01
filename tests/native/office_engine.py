"""The real office engine for the editor tests: a Mac application, or on Linux a folder of fetch_office_engine.py."""

import os
import sys
from pathlib import Path
from unittest.mock import patch

BUNDLE = os.getenv("IOAI_TEST_BUNDLE") if sys.platform == "darwin" else None
FOLDER = os.getenv("IOAI_TEST_OFFICE") if sys.platform in ("linux", "win32") else None
AVAILABLE = bool(BUNDLE or FOLDER)
NEEDED = "needs IOAI_TEST_BUNDLE on a Mac or IOAI_TEST_OFFICE on Linux or Windows"


def paths():
    """The editor and the engine."""
    from engine import linux_bundle, windows_bundle
    from engine.mac_bundle import bundle_paths

    if FOLDER:
        bundle = windows_bundle if sys.platform == "win32" else linux_bundle
        return bundle.packaged(Path(FOLDER).resolve(strict=True))
    helper, engine = bundle_paths(Path(BUNDLE).resolve(strict=True))
    if os.getenv("IOAI_TEST_HELPER"):
        helper = Path(os.environ["IOAI_TEST_HELPER"]).resolve(strict=True)
    return helper, engine


def act_packaged(test):
    """On a Mac the document checker of the packaged application is used. On Linux it runs from source."""
    if BUNDLE:
        contents = Path(BUNDLE).resolve() / "Contents"
        test.enterContext(patch.object(sys, "executable", str(contents / "MacOS/Innovative Office AI")))
        test.enterContext(patch.object(sys, "frozen", True, create=True))
        test.enterContext(patch.object(sys, "_MEIPASS", str(contents / "Frameworks"), create=True))
