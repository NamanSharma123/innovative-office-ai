"""The user's own settings, kept in the application data folder. Unknown or damaged values become the defaults."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from core.atomic import atomic_output
from core.offline import application_folder

FILE_NAME = "settings.json"
# Defaults placed in the application folder by the installer (OEM provisioning); the user's own choice wins.
PROVISIONING = "provisioning.json"
_MAX_BYTES = 4096
THEMES = ("system", "light", "dark")
RETENTION_HOURS = (1, 720)
LOW_DISK_GB = (1, 100)
AUTOSAVE_MINUTES = (0, 60)  # 0 turns autosave off


@dataclass(frozen=True)
class AppSettings:
    theme: str = "light"  # Crystal White unless the person chose otherwise (an existing valid choice is kept)
    # Age at which temporary files and unchanged working copies may be removed.
    retention_hours: int = 24
    low_disk_gb: int = 2
    # How often a document with unsaved changes is copied to a private recovery snapshot. 0 = never.
    autosave_minutes: int = 5


def _number(value: object, bounds: tuple[int, int], default: int) -> int:
    valid = isinstance(value, int) and not isinstance(value, bool) and bounds[0] <= value <= bounds[1]
    return value if valid else default  # type: ignore[return-value]


def load(data_directory: Path, application: Path | None = None) -> AppSettings:
    source = data_directory / FILE_NAME
    application = application or application_folder()
    if not source.exists() and application is not None:
        source = application / PROVISIONING
    try:
        with source.open("rb") as handle:
            data = json.loads(handle.read(_MAX_BYTES))
    except (OSError, ValueError, RecursionError):
        return AppSettings()
    if not isinstance(data, dict):
        return AppSettings()
    default = AppSettings()
    theme = data.get("theme")
    return AppSettings(
        theme=theme if theme in THEMES else default.theme,
        retention_hours=_number(data.get("retention_hours"), RETENTION_HOURS, default.retention_hours),
        low_disk_gb=_number(data.get("low_disk_gb"), LOW_DISK_GB, default.low_disk_gb),
        autosave_minutes=_number(data.get("autosave_minutes"), AUTOSAVE_MINUTES, default.autosave_minutes),
    )


def save(data_directory: Path, settings: AppSettings) -> None:
    with atomic_output(data_directory / FILE_NAME, overwrite=True) as temporary:
        temporary.write_text(json.dumps(asdict(settings)), encoding="utf-8")
