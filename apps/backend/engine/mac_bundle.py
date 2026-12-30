"""Layout of the suite's private macOS office engine; no system LibreOffice fallback."""

import subprocess
from pathlib import Path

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
    subprocess.run(  # noqa: S603 - fixed pinned engine
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", SIGNER, str(office)],
        check=True, timeout=30, capture_output=True,
    )
