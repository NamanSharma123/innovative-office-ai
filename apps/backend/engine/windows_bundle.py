"""Layout of the private office engine of the live editor on Windows. An installed LibreOffice is never used."""

from pathlib import Path

from engine import linux_bundle

HELPER = "ioai-office.dll"
ENGINE = "office-engine"
# LibreOffice 26.8.3 as Windows Installer unpacks it from The Document Foundation's package, without the languages that
# the editor does not use (scripts/dev/fetch_office_engine_windows.py). Read by `linux_bundle.identity`. Seen once, on a
# hosted Windows Server; a second computer must confirm it before release.
IDENTITY = "1f476673f8edddcdb7ba20be367b12f658e8af529c0df4c2ec50acf1a21d1a04"


def packaged(folder: Path) -> tuple[Path, Path]:
    return folder / HELPER, folder / ENGINE


def verify_engine(engine: Path) -> None:
    if not IDENTITY or engine.is_junction() or linux_bundle.identity(engine) != IDENTITY:
        raise ValueError("Missing or changed private office engine")
