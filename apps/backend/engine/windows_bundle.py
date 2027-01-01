"""Layout of the private office engine of the live editor on Windows. An installed LibreOffice is never used."""

from pathlib import Path

from engine import linux_bundle

HELPER = "ioai-office.dll"
ENGINE = "office-engine"
# Every file of LibreOffice 26.8.3 as Windows Installer unpacks it from The Document Foundation's package, read by
# `linux_bundle.identity`. Seen once, on a hosted Windows Server; a second computer must confirm it before release.
IDENTITY = "a87fa20defee051bb5f5eddec63e40bb00fda701f041f57511acc325bb9fe686"


def packaged(folder: Path) -> tuple[Path, Path]:
    return folder / HELPER, folder / ENGINE


def verify_engine(engine: Path) -> None:
    if not IDENTITY or engine.is_junction() or linux_bundle.identity(engine) != IDENTITY:
        raise ValueError("Missing or changed private office engine")
