"""Atomic outputs: a destination holds either its old content or the complete new content (SR-15)."""

import contextlib
import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def _settle(descriptor: int) -> None:
    """Waits until the content is on the disk. On a Mac `fsync` leaves it in the drive's own memory, which a power cut
    empties, so the drive is asked to write that out as well."""
    os.fsync(descriptor)
    if sys.platform == "darwin":
        import fcntl

        # Network and some external volumes do not offer it.
        with contextlib.suppress(OSError):
            fcntl.fcntl(descriptor, fcntl.F_FULLFSYNC)


def _settle_folder(folder: Path) -> None:
    """The new name must survive a power cut too. The file is already complete, so a refusal is not an error."""
    if os.name == "nt":
        return
    with contextlib.suppress(OSError):
        descriptor = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


@contextmanager
def atomic_output(target: Path, *, overwrite: bool = False) -> Iterator[Path]:
    """Yields a temporary path beside `target`. It is published only if the block succeeds.

    Without `overwrite`, an existing file is never replaced, including one created while the block ran.
    """
    if not overwrite and target.exists():
        raise FileExistsError("target_exists")
    descriptor, name = tempfile.mkstemp(prefix=".ioai-", suffix=".partial", dir=target.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        yield temporary
        with temporary.open("r+b") as handle:
            _settle(handle.fileno())
        if overwrite:
            temporary.replace(target)
        elif os.name == "nt":
            # Windows rename refuses an existing destination.
            temporary.rename(target)
        else:
            # POSIX rename would replace; a hard link fails if the destination exists.
            target.hardlink_to(temporary)
        _settle_folder(target.parent)
    finally:
        temporary.unlink(missing_ok=True)
