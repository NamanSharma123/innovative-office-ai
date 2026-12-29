"""Why the window did not open, as a fixed code. No paths and no exception text leave this module.

Nothing here repairs or unblocks anything: a file Windows marked as downloaded stays marked until the owner
of the computer decides otherwise.
"""

import os
import sys
import traceback
from pathlib import Path

FILES_BLOCKED = "program_files_blocked"
DOTNET_FAILED = "dotnet_bridge_failed"
# The files of pythonnet and clr_loader that are on the stack when the .NET runtime cannot be loaded.
_BRIDGE_FILES = frozenset({"clr.py", "netfx.py"})


def runtime_library() -> Path | None:
    """The .NET assembly pythonnet loads in a packaged build. A run from source has nothing to check."""
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) / "pythonnet" / "runtime" / "Python.Runtime.dll" if bundle else None


def marked_as_downloaded(path: Path) -> bool:
    """Whether Windows keeps a Zone.Identifier stream on the file; .NET refuses to load such an assembly."""
    return os.name == "nt" and os.path.exists(f"{path}:Zone.Identifier")


def classify(error: BaseException, library: Path | None) -> str:
    """The code to report for an exception that stopped the window from opening."""
    # walk_tb, not extract_tb: only the file names are needed, and no source file is opened.
    frames = traceback.walk_tb(error.__traceback__)
    if not any(Path(frame.f_code.co_filename).name in _BRIDGE_FILES for frame, _ in frames):
        return "window_failed"
    return FILES_BLOCKED if library is not None and marked_as_downloaded(library) else DOTNET_FAILED
