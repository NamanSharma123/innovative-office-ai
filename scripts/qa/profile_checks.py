"""Check two synthetic profiles under one OS login, including restart."""

import json
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps/backend"))


def check_profile(profile: Path, label: str, fresh: bool) -> None:
    from core import app_settings
    from engine import recovery
    from engine.editor import recovery_root_for

    profiles = profile / "editor-profiles"
    expected = app_settings.AppSettings(theme="dark" if label == "first" else "system")
    name = label + ".docx"
    if fresh:
        if recovery.list_items(profiles) or (profile / app_settings.FILE_NAME).exists():
            raise RuntimeError("Unexpected data in fresh profile")
        app_settings.save(profile, expected)
        folder = recovery_root_for(profiles) / ("editor-" + "a" * 32) / "user/backup"
        folder.mkdir(parents=True, mode=0o700)
        # Marker only. No document parser is invoked.
        (folder / name).write_bytes(label.encode())
    if app_settings.load(profile) != expected:
        raise RuntimeError("Wrong preferences")
    items = recovery.list_items(profiles)
    if [item.name for item in items] != [name]:
        raise RuntimeError("Wrong recovery listing")
    if recovery.find(profiles, items[0].set_id, name).read_bytes() != label.encode():
        raise RuntimeError("Wrong recovery contents")


def verify(command: list[str]) -> None:
    with tempfile.TemporaryDirectory(dir=Path.home().resolve()) as directory:
        for index, label in enumerate(("first", "second", "first", "second")):
            profile = Path(directory) / label
            result = subprocess.run(  # noqa: S603 - local build
                [*command, "--check", "--data-dir", str(profile)],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode:
                raise RuntimeError(f"Desktop startup failed ({result.returncode})")
            status = json.loads(result.stdout)
            if not (
                status.get("ready") is True
                and status.get("clean_shutdown") is True
                and status.get("debug") is False
                and status.get("host") == "127.0.0.1"
                and status.get("ui_files", 0) > 0
            ):
                raise RuntimeError("Startup policy failed")
            check_profile(profile, label, index < 2)
            database = profile / "db/app.sqlite3"
            if not database.is_file():
                raise RuntimeError("Profile database missing")
            if not database.resolve().is_relative_to(profile):
                raise RuntimeError("Profile database outside private directory")
            with closing(sqlite3.connect(database)) as db, db:
                if index < 2:
                    db.execute("CREATE TABLE preview_marker (profile TEXT)")
                    db.execute("INSERT INTO preview_marker VALUES (?)", (label,))
                if db.execute("SELECT profile FROM preview_marker").fetchall() != [(label,)]:
                    raise RuntimeError("Wrong profile after restart")
            print(sys.platform, label, status["ui_files"], "assets, seconds", status["startup_seconds"])


if __name__ == "__main__":
    verify([sys.argv[1]])
