"""Layout of the private office engine of the live editor on Windows. An installed LibreOffice is never used."""

from pathlib import Path

HELPER = "ioai-office.dll"
ENGINE = "office-engine"


def packaged(folder: Path) -> tuple[Path, Path]:
    return folder / HELPER, folder / ENGINE
