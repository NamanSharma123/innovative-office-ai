"""The user's own settings, kept in the application data folder. Unknown or damaged values become the defaults."""

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from core.atomic import atomic_output
from core.offline import application_folder
from core.private_dirs import ensure_private_directory

FILE_NAME = "settings.json"
# Defaults placed in the application folder by the installer (OEM provisioning); the user's own choice wins.
PROVISIONING = "provisioning.json"
_MAX_BYTES = 16384
THEMES = ("system", "light", "dark")
RETENTION_HOURS = (1, 720)
LOW_DISK_GB = (1, 100)
AUTOSAVE_MINUTES = (0, 60)  # 0 turns autosave off
LIVE_AUTOSAVE_SECONDS = (0, 15, 30, 60, 120, 300, 600)
RECOVERY_DAYS = (0, 365)
# Lists the screen fills: names only, bounded, and nothing in them is ever run or opened by the service.
LISTS = {"quick_access": 8, "ribbon_hidden": 12, "favorite_actions": 8, "favorite_templates": 60}
_ITEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9 -]{0,39}")


_own_folder: Path | None = None


def keep_in(folder: Path | None) -> None:
    """A folder only for the settings, as Linux wants it. Without one they lie in the data folder."""
    global _own_folder
    _own_folder = folder


@dataclass(frozen=True)
class AppSettings:
    theme: str = "light"  # Crystal White unless the person chose otherwise (an existing valid choice is kept)
    # Age at which temporary files and unchanged working copies may be removed.
    retention_hours: int = 24
    low_disk_gb: int = 2
    # How often a document with unsaved changes is copied to a private recovery snapshot. 0 = never.
    autosave_minutes: int = 5
    # The macOS editor: the longest a change waits before it is in a recovery copy. 0 = never.
    live_autosave_seconds: int = 15
    # Age at which the macOS editor's recovery copies are deleted. 0 = only when the user removes them.
    recovery_days: int = 0
    # The editor's ribbon and the favourites, as the user arranged them.
    ribbon_compact: bool = False
    quick_access: list[str] = field(default_factory=lambda: ["save", "undo", "redo"])
    ribbon_hidden: list[str] = field(default_factory=list)
    favorite_actions: list[str] = field(default_factory=list)
    favorite_templates: list[str] = field(default_factory=list)


def names(value: object, limit: int) -> list[str] | None:
    """The list if every item is a plain short name and none repeats, otherwise None."""
    valid = isinstance(value, list) and len(value) <= limit and all(
        isinstance(item, str) and _ITEM.fullmatch(item) for item in value) and len(set(value)) == len(value)
    return list(value) if valid else None  # type: ignore[call-overload]


def _number(value: object, bounds: tuple[int, int], default: int) -> int:
    valid = isinstance(value, int) and not isinstance(value, bool) and bounds[0] <= value <= bounds[1]
    return value if valid else default  # type: ignore[return-value]


def load(data_directory: Path, application: Path | None = None) -> AppSettings:
    source = data_directory / FILE_NAME
    if _own_folder is not None and (_own_folder / FILE_NAME).exists():
        source = _own_folder / FILE_NAME  # else those of an earlier version, until the next change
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
    lists = {name: getattr(default, name) if (found := names(data.get(name), limit)) is None else found
             for name, limit in LISTS.items()}
    theme, seconds = data.get("theme"), data.get("live_autosave_seconds")
    return AppSettings(
        theme=theme if theme in THEMES else default.theme,
        retention_hours=_number(data.get("retention_hours"), RETENTION_HOURS, default.retention_hours),
        low_disk_gb=_number(data.get("low_disk_gb"), LOW_DISK_GB, default.low_disk_gb),
        autosave_minutes=_number(data.get("autosave_minutes"), AUTOSAVE_MINUTES, default.autosave_minutes),
        live_autosave_seconds=seconds if type(seconds) is int and seconds in LIVE_AUTOSAVE_SECONDS
        else default.live_autosave_seconds,
        recovery_days=_number(data.get("recovery_days"), RECOVERY_DAYS, default.recovery_days),
        ribbon_compact=data.get("ribbon_compact") is True,
        **lists,
    )


def save(data_directory: Path, settings: AppSettings) -> None:
    folder = ensure_private_directory(_own_folder) if _own_folder is not None else data_directory
    with atomic_output(folder / FILE_NAME, overwrite=True) as temporary:
        temporary.write_text(json.dumps(asdict(settings)), encoding="utf-8")
