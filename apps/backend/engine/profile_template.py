"""A pre-initialised LibreOffice profile, so that each start does not build one from nothing.

Every operation still gets its own new profile; this only seeds it. The template is made from the profile of a run of
its own that only creates a BLANK document (adapter._build_template), never from an engine that handled content,
because the visible editor is seeded from it too. Its settings file is not kept: `write_hardened_profile` writes the
security settings into the seeded profile every time. A copy containing a link or junction is thrown away.
Measured 2026-12-07: engine start about 1.8 s with an empty profile, about 0.65 s seeded.
"""

import contextlib
import re
import shutil
import tempfile
from pathlib import Path

from core.private_dirs import PrivateDirectoryError, ensure_private_directory

MAX_TEMPLATE_BYTES = 16 * 1024 * 1024
# Anything that records activity is left out.
_LEFT_OUT = ("registrymodifications.xcu", "backup", "temp", "crash", ".lock", "*.lck")


def _folder(root: Path, version: str) -> Path:
    return root / ("v" + re.sub(r"[^0-9.]", "", version))


def _tree_is_plain(folder: Path) -> bool:
    total = 0
    for entry in folder.rglob("*"):
        if entry.is_symlink() or entry.is_junction():
            return False
        if entry.is_file():
            total += entry.stat().st_size
    return total <= MAX_TEMPLATE_BYTES


def seed(root: Path | None, version: str | None, profile: Path) -> bool:
    """Copies the template into a new, empty profile folder. On any problem the profile starts from nothing."""
    if root is None or version is None:
        return False
    source = _folder(root, version)
    try:
        if source.is_symlink() or source.is_junction() or not source.is_dir() or not _tree_is_plain(source):
            return False
        shutil.copytree(source, profile, dirs_exist_ok=True)
    except OSError:
        shutil.rmtree(profile / "user", ignore_errors=True)
        return False
    return True


def capture(root: Path | None, version: str | None, used_profile: Path) -> None:
    """Keeps the profile of a blank-document run as the template, once per engine version. Failures are ignored."""
    if root is None or version is None:
        return
    target = _folder(root, version)
    if target.exists():
        return
    with contextlib.suppress(OSError, PrivateDirectoryError):
        ensure_private_directory(root)
        staging = Path(tempfile.mkdtemp(prefix="staging-", dir=root))
        try:
            shutil.copytree(
                used_profile, staging, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*_LEFT_OUT), symlinks=True
            )
            if _tree_is_plain(staging):
                staging.rename(target)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
