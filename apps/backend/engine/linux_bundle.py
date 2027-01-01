"""Layout and identity of the private office engine on Linux. A LibreOffice installed on the computer is never used."""

import hashlib
import stat
from pathlib import Path

HELPER = "libioai-office.so"
ENGINE = "office-engine"
# Every file of LibreOffice 26.8.3 as The Document Foundation published it for 64-bit Linux, as `identity` reads it.
# Made by scripts/dev/fetch_office_engine.py from the archive whose checksum is pinned there.
IDENTITY = "ed38d5d0f6675f27eb0e5987169eceea6e5d68ed7502d373476ebdfabd93b2c9"


def packaged(folder: Path) -> tuple[Path, Path]:
    return folder / HELPER, folder / ENGINE


def identity(engine: Path) -> str:
    """One checksum over the name, kind and contents of every entry. Changed, missing and added files all alter it."""
    digest = hashlib.sha256()
    for path in sorted(engine.rglob("*"), key=lambda item: item.relative_to(engine).as_posix()):
        name = path.relative_to(engine).as_posix()
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            line = f"link {path.readlink()}"
        elif stat.S_ISREG(info.st_mode):
            with path.open("rb") as handle:
                line = "file " + hashlib.file_digest(handle, "sha256").hexdigest()
        elif stat.S_ISDIR(info.st_mode):
            line = "folder"
        else:
            raise ValueError("Unexpected entry in the office engine")
        digest.update(f"{name}\0{line}\n".encode(errors="surrogateescape"))
    return digest.hexdigest()


def verify_engine(engine: Path) -> None:
    if engine.is_symlink() or not engine.is_dir() or identity(engine) != IDENTITY:
        raise ValueError("Missing or changed private office engine")
