"""Development storage root: create, measure and clean. Never packaged.

    python scripts/dev/dev_storage.py init  <root>
    python scripts/dev/dev_storage.py check <root>
    python scripts/dev/dev_storage.py usage <root>
    python scripts/dev/dev_storage.py clean <root> [--older-than-days N] [--apply]
    python scripts/dev/dev_storage.py preflight <folder> [--min-free-gb N]

`clean` only previews unless --apply is given. It looks at nothing but test and engine leftovers directly inside
<root>/temp, in a root this script created. It never touches caches, application data, backups or reports.
"""

import argparse
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "backend"))

from core.private_dirs import ensure_private_directory, verify_private_directory  # noqa: E402

MARKER = ".ioai-dev-root"
FOLDERS = ("temp", "cache", "runtime")
# Also LibreOffice's own scratch folders (lu*.tmp), which a stopped test engine leaves behind.
LEFTOVER = re.compile(r"(ioai-|pytest-of-|tmp).*|lu[0-9a-z]+\.tmp")


def require_root(root: Path) -> None:
    if not (root / MARKER).is_file():
        raise SystemExit("not a development storage root (run init first)")
    verify_private_directory(root)


def init(root: Path) -> None:
    if not root.is_absolute():
        raise SystemExit("the root must be an absolute path")
    if root.exists() and any(root.iterdir()):
        require_root(root)
    else:
        ensure_private_directory(root)
        (root / MARKER).write_text("Innovative Office AI development storage\n", encoding="utf-8")
    for name in FOLDERS:
        (root / name).mkdir(exist_ok=True)


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def tree_size(path: Path) -> int:
    """Links are not followed and not counted."""
    total = 0
    pending = [path]
    while pending:
        for entry in pending.pop().iterdir():
            if is_link(entry):
                continue
            if entry.is_dir():
                pending.append(entry)
            else:
                total += entry.stat().st_size
    return total


def newest_change(path: Path) -> float:
    """The latest modification anywhere inside, so a folder still being written to is not treated as old."""
    latest = path.stat().st_mtime
    if path.is_dir():
        for entry in path.iterdir():
            if not is_link(entry):
                latest = max(latest, newest_change(entry))
    return latest


def stale_entries(root: Path, older_than_days: float, now: float | None = None) -> list[Path]:
    require_root(root)
    limit = (time.time() if now is None else now) - older_than_days * 86400
    temp = root / "temp"
    if is_link(temp):
        raise SystemExit("the temp folder is a link; nothing was checked")
    return sorted(
        entry for entry in temp.iterdir()
        if LEFTOVER.fullmatch(entry.name) and not is_link(entry) and newest_change(entry) < limit
    )


def clean(root: Path, older_than_days: float, apply: bool) -> int:
    freed = 0
    for entry in stale_entries(root, older_than_days):
        size = tree_size(entry) if entry.is_dir() else entry.stat().st_size
        print(f"{'removing' if apply else 'would remove'} {size / 1e6:9.1f} MB  {entry.name}")
        if apply:
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
            if entry.exists():
                print(f"  in use or protected, kept: {entry.name}")
                continue
        freed += size
    print(f"{'removed' if apply else 'removable'}: {freed / 1e6:.1f} MB")
    return freed


def preflight(folder: Path, min_free_gb: float) -> int:
    """1 if the drive holding `folder` has too little free space to start a large test or build run."""
    free = shutil.disk_usage(folder).free / 1e9
    if free < min_free_gb:
        print(f"not enough disk space on {folder.anchor}: {free:.1f} GB free, {min_free_gb:.1f} GB needed")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dev_storage")
    parser.add_argument("command", choices=("init", "check", "usage", "clean", "preflight"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--older-than-days", type=float, default=3)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--min-free-gb", type=float, default=3)
    options = parser.parse_args(argv)
    if options.command == "preflight":
        return preflight(options.root, options.min_free_gb)
    if options.command == "init":
        init(options.root)
        print("ready")
    elif options.command == "check":
        require_root(options.root)
    elif options.command == "usage":
        require_root(options.root)
        for entry in sorted(options.root.iterdir()):
            if entry.is_dir() and not is_link(entry):
                print(f"{tree_size(entry) / 1e6:9.1f} MB  {entry.name}")
        print(f"{shutil.disk_usage(options.root).free / 1e9:9.1f} GB  free on this drive")
    else:
        if options.older_than_days < 1:
            raise SystemExit("--older-than-days must be at least 1, to protect running jobs")
        clean(options.root, options.older_than_days, options.apply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
