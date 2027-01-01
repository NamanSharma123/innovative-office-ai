"""Layout of the suite's private macOS office engine; no system LibreOffice fallback."""

import hashlib
import os
import subprocess
import sys
import threading
from pathlib import Path

from engine import linux_bundle, windows_bundle

SIGNER = ('-R=anchor apple generic and identifier "org.libreoffice.script" '
          'and certificate leaf[subject.OU] = "7P5S3ZLCN7" and cdhash H"55485a06e42aafb07bc99329e196c3f8731b0b28"')


def bundle_paths(app: Path) -> tuple[Path, Path]:
    """Both executables move with the suite when the user drags the app to Applications."""
    helpers = app / "Contents/Helpers"
    return helpers / "ioai-office", helpers / "LibreOffice.app"


def verify_engine(office: Path) -> None:
    """Retain and verify the original engine's pinned identity, never re-sign it as our own."""
    if office.is_symlink() or not office.is_dir():
        raise ValueError("Missing or linked private LibreOffice engine")
    if sys.platform == "linux":
        linux_bundle.verify_engine(office)
        return
    if sys.platform == "win32":
        windows_bundle.verify_engine(office)
        return
    subprocess.run(  # noqa: S603 - fixed pinned engine
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", SIGNER, str(office)],
        check=True, timeout=30, capture_output=True,
    )


_checked: dict[str, bytes] = {}
_checking = threading.Lock()


def _fingerprint(office: Path) -> bytes:
    """Every entry of the engine with its size, inode and times. The system sets ctime on each change of a file, its
    contents, name or rights, and offers no way to set it back."""
    digest = hashlib.sha256()
    pending = [os.fspath(office)]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in sorted(entries, key=lambda item: item.name):
                info = entry.stat(follow_symlinks=False)
                digest.update(f"{entry.path}\0{info.st_ino} {info.st_size} {info.st_mode} {info.st_mtime_ns} "
                              f"{info.st_ctime_ns}\n".encode(errors="surrogateescape"))
                if entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
    return digest.digest()


def ensure_engine(office: Path) -> None:
    """The full signature check, repeated in this process only if anything in the engine has changed since."""
    with _checking:
        name = os.fspath(office)
        if office.is_symlink() or not office.is_dir():
            _checked.pop(name, None)
            raise ValueError("Missing or linked private LibreOffice engine")
        before = _fingerprint(office)
        if _checked.get(name) == before:
            return
        _checked.pop(name, None)
        verify_engine(office)
        if _fingerprint(office) != before:
            raise ValueError("The engine changed while it was checked")
        _checked[name] = before
