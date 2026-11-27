"""Atomic outputs: a destination holds either its old content or the complete new content (SR-15)."""

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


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
            os.fsync(handle.fileno())
        if overwrite:
            temporary.replace(target)
        elif os.name == "nt":
            # Windows rename refuses an existing destination.
            temporary.rename(target)
        else:
            # POSIX rename would replace; a hard link fails if the destination exists.
            target.hardlink_to(temporary)
    finally:
        temporary.unlink(missing_ok=True)
