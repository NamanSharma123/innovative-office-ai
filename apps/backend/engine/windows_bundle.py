"""Layout of the private office engine of the live editor on Windows. An installed LibreOffice is never used."""

from pathlib import Path

from engine import linux_bundle

HELPER = "ioai-office.dll"
ENGINE = "office-engine"
# Every file of LibreOffice 26.8.3 as Windows Installer unpacks it from The Document Foundation's package, read by
# `linux_bundle.identity`. Empty: not pinned yet, and then no engine is accepted.
IDENTITY = ""


def packaged(folder: Path) -> tuple[Path, Path]:
    return folder / HELPER, folder / ENGINE


def verify_engine(engine: Path) -> None:
    if not IDENTITY or engine.is_junction() or linux_bundle.identity(engine) != IDENTITY:
        raise ValueError("Missing or changed private office engine")
