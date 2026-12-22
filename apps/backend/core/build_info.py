"""Which source this application was built from.

The packaging script writes ``build_info.json`` beside the application's libraries: the full source commit, whether the
working tree had uncommitted changes, and the build time. A run from source has no such file and says so; nothing here
runs a program or touches the network.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

_COMMIT = re.compile(r"[0-9a-f]{40}")
UNKNOWN: dict[str, Any] = {"commit": "", "dirty": False, "built_at": "", "label": "development (not a packaged build)"}


def _file() -> Path | None:
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) / "build_info.json" if base else None


def read() -> dict[str, Any]:
    path = _file()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else None
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        return dict(UNKNOWN)
    commit, dirty, built = data.get("commit"), data.get("dirty"), data.get("built_at")
    if not (isinstance(commit, str) and isinstance(dirty, bool) and isinstance(built, str)):
        return dict(UNKNOWN)
    if not _COMMIT.fullmatch(commit):
        return dict(UNKNOWN)
    return {"commit": commit, "dirty": dirty, "built_at": built[:32],
            "label": f"{commit[:7]}{' + uncommitted changes' if dirty else ''}, built {built[:10]}"}
