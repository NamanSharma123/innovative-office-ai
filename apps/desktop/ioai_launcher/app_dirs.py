"""Per-user application data location for each supported OS, with an optional configured override.

An administrator (or a developer) may set IOAI_DATA_DIR to keep the data on another local drive. The value is
untrusted: anything that is not a plain, local, unsynchronised folder private to this user is refused, and the
application does not fall back to the default, because that would silently split the user's data.
"""

import os
import sys
from pathlib import Path

from core.private_dirs import ensure_private_directory, verify_ancestors, verify_private_directory
from ioai_launcher.local_volume import local_volume

WINDOWS_MACOS_NAME = "InnovativeOfficeAI"
LINUX_NAME = "innovative-office-ai"
OVERRIDE_VARIABLE = "IOAI_DATA_DIR"
_SYNC_VARIABLES = ("OneDrive", "OneDriveCommercial", "OneDriveConsumer")


def data_directory(platform: str = sys.platform, environment: dict[str, str] | None = None) -> Path:
    env = dict(os.environ) if environment is None else environment
    override = env.get(OVERRIDE_VARIABLE)
    if override:
        return configured_directory(override, env)
    if platform == "win32":
        base = env.get("LOCALAPPDATA")
        if not base or not Path(base).is_absolute():
            raise RuntimeError("LOCALAPPDATA is not available")
        return Path(base) / WINDOWS_MACOS_NAME
    if platform == "darwin":
        support = _macos_search_directory("NSApplicationSupportDirectory")
        return (support or Path.home() / "Library" / "Application Support") / WINDOWS_MACOS_NAME
    xdg = env.get("XDG_DATA_HOME", "")
    # The XDG specification requires ignoring relative values.
    root = Path(xdg) if xdg.startswith("/") else Path.home() / ".local" / "share"
    return root / LINUX_NAME


def settings_directory(platform: str = sys.platform, environment: dict[str, str] | None = None) -> Path | None:
    """Where Linux keeps a person's settings. None elsewhere: there they lie in the application's data folder."""
    if platform in ("win32", "darwin"):
        return None
    env = dict(os.environ) if environment is None else environment
    xdg = env.get("XDG_CONFIG_HOME", "")
    root = Path(xdg) if xdg.startswith("/") else Path.home() / ".config"
    return root / LINUX_NAME


def cache_directory(platform: str = sys.platform, environment: dict[str, str] | None = None) -> Path:
    """Per-user cache root, separate from durable settings and documents."""
    env = dict(os.environ) if environment is None else environment
    if platform == "win32":
        base = env.get("LOCALAPPDATA")
        if not base or not Path(base).is_absolute():
            raise RuntimeError("LOCALAPPDATA is not available")
        return Path(base) / WINDOWS_MACOS_NAME / "cache"
    if platform == "darwin":
        caches = _macos_search_directory("NSCachesDirectory")
        return (caches or Path.home() / "Library" / "Caches") / WINDOWS_MACOS_NAME
    xdg = env.get("XDG_CACHE_HOME", "")
    root = Path(xdg) if xdg.startswith("/") else Path.home() / ".cache"
    return root / LINUX_NAME


def log_directory(platform: str = sys.platform, environment: dict[str, str] | None = None) -> Path:
    """Per-user application logs in the operating system's conventional log location."""
    env = dict(os.environ) if environment is None else environment
    if platform == "darwin":
        library = _macos_search_directory("NSLibraryDirectory")
        return (library or Path.home() / "Library") / "Logs" / WINDOWS_MACOS_NAME
    if platform == "win32":
        base = env.get("LOCALAPPDATA")
        if not base or not Path(base).is_absolute():
            raise RuntimeError("LOCALAPPDATA is not available")
        return Path(base) / WINDOWS_MACOS_NAME / "logs"
    xdg = env.get("XDG_STATE_HOME", "")
    root = Path(xdg) if xdg.startswith("/") else Path.home() / ".local" / "state"
    return root / LINUX_NAME / "logs"


def temporary_directory(platform: str = sys.platform, environment: dict[str, str] | None = None) -> Path:
    """App-specific temporary files live below the app cache and can be purged safely."""
    return cache_directory(platform, environment) / "tmp"


def _macos_search_directory(name: str) -> Path | None:
    """Ask Foundation for a sandbox-aware user Library directory when PyObjC is available."""
    try:
        import Foundation
    except ImportError:
        return None
    directory = getattr(Foundation, name)
    matches = Foundation.NSSearchPathForDirectoriesInDomains(directory, Foundation.NSUserDomainMask, True)
    return Path(str(matches[0])) if matches else None


def configured_directory(value: str, environment: dict[str, str]) -> Path:
    """Creates or verifies the configured folder. Raises RuntimeError with a fixed message.

    A folder that already has contents is only verified, never re-permissioned: pointing the application at
    an existing folder must not change who can read it.
    """
    path = Path(value)
    if "\0" in value or value.startswith(("\\\\", "//")) or not path.is_absolute() or ".." in path.parts:
        raise RuntimeError("configured data directory must be an absolute local path")
    try:
        return _checked_directory(path, environment)
    except (OSError, ValueError) as error:
        raise RuntimeError("configured data directory is not private to this user") from error


def _checked_directory(path: Path, environment: dict[str, str]) -> Path:
    if sys.platform == "win32" and not local_volume(path):
        raise RuntimeError("configured data directory must be on a fixed local drive")
    if any(part.is_symlink() or part.is_junction() for part in (path, *path.parents)):
        raise RuntimeError("configured data directory must not be reached through a link")
    wanted = Path(os.path.normcase(path))
    for name in _SYNC_VARIABLES:
        synced = environment.get(name)
        if synced and wanted.is_relative_to(os.path.normcase(synced)):
            raise RuntimeError("configured data directory must not be in a synchronised folder")
    if sys.platform == "darwin":
        cloud_roots = (
            Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs",
            Path.home() / "Library" / "CloudStorage",
        )
        if any(wanted.is_relative_to(os.path.normcase(root)) for root in cloud_roots):
            raise RuntimeError("configured data directory must not be in a synchronised folder")
    # Intermediate folders are never created: another account could plant a link there while they are made.
    if not path.parent.is_dir():
        raise RuntimeError("the parent of the configured data directory must already exist")
    if sys.platform != "win32" and not local_volume(path):
        raise RuntimeError("configured data directory must be on a local volume")
    verify_ancestors(path)
    if path.exists() and any(path.iterdir()):
        verify_private_directory(path)
    else:
        ensure_private_directory(path)
    # Checked again after creation, in case a parent became a link in between.
    if os.path.normcase(path.resolve(strict=True)) != os.path.normcase(path.absolute()):
        raise RuntimeError("configured data directory must not be reached through a link")
    return path
