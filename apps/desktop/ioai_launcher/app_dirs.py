"""Per-user application data location for each supported OS."""

import os
import sys
from pathlib import Path

WINDOWS_MACOS_NAME = "InnovativeOfficeAI"
LINUX_NAME = "innovative-office-ai"


def data_directory(platform: str = sys.platform, environment: dict[str, str] | None = None) -> Path:
    env = dict(os.environ) if environment is None else environment
    if platform == "win32":
        base = env.get("LOCALAPPDATA")
        if not base or not Path(base).is_absolute():
            raise RuntimeError("LOCALAPPDATA is not available")
        return Path(base) / WINDOWS_MACOS_NAME
    if platform == "darwin":
        return Path.home() / "Library" / "Application Support" / WINDOWS_MACOS_NAME
    xdg = env.get("XDG_DATA_HOME", "")
    # The XDG specification requires ignoring relative values.
    root = Path(xdg) if xdg.startswith("/") else Path.home() / ".local" / "share"
    return root / LINUX_NAME
