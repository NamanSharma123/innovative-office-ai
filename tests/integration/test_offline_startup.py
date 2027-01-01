"""Start-up of the real entry point in a separate process: restart and recovery after a kill."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HOLD = """
import os, sys, time
from pathlib import Path
os.umask(0o077)
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
import django
django.setup()
from ioai_launcher.server import LocalServer
from ioai_launcher.app_dirs import configured_directory
# Prepared as the entry point does it; on Windows a folder made in another way is refused as not private.
server = LocalServer(configured_directory(sys.argv[1], dict(os.environ)))
server.start()
print("ready", flush=True)
time.sleep(120)
"""


def _environment() -> dict[str, str]:
    paths = os.pathsep.join(str(ROOT / "apps" / name) for name in ("backend", "desktop"))
    return {**os.environ, "PYTHONPATH": paths}


def _check(data: Path, ui: Path) -> dict[str, object]:
    # A permissive parent umask: the entry point itself must keep its files private.
    options = {"umask": 0o022} if os.name == "posix" else {}
    result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [sys.executable, "-m", "ioai_launcher", "--check", "--data-dir", str(data), "--ui-dir", str(ui)],
        env=_environment(), capture_output=True, text=True, timeout=60, check=False, **options,
    )
    report: dict[str, object] = json.loads(result.stdout.strip().splitlines()[-1])
    return report


def test_the_entry_point_starts_twice_under_a_permissive_umask(tmp_path: Path, fake_ui: Path) -> None:
    """TEST-LAUNCH-05"""
    for _ in range(2):
        report = _check(tmp_path / "data", fake_ui)
        assert report["ready"] is True and report["clean_shutdown"] is True
    if os.name == "posix":
        assert (tmp_path / "data" / "db" / "app.sqlite3").stat().st_mode & 0o077 == 0


def test_start_up_succeeds_after_the_process_is_killed(tmp_path: Path, fake_ui: Path) -> None:
    """TEST-LAUNCH-05"""
    data = tmp_path / "data"
    child = subprocess.Popen(  # noqa: S603 - fixed argument list, no shell
        [sys.executable, "-c", _HOLD, str(data)], env=_environment(), stdout=subprocess.PIPE, text=True,
    )
    try:
        assert child.stdout is not None and child.stdout.readline().strip() == "ready"
        assert _check(data, fake_ui)["error"] == "already_running"
    finally:
        child.kill()
        child.communicate(timeout=30)
    assert _check(data, fake_ui)["ready"] is True
