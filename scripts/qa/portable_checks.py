"""Dependency-free platform checks. A green run is not installed application acceptance."""
import compileall
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("apps/desktop", "apps/backend", "tests/native")]


def main() -> int:
    if not all(compileall.compile_dir(ROOT / folder, quiet=1) for folder in ("apps/backend", "apps/desktop")):
        return 1
    suite = unittest.defaultTestLoader.loadTestsFromNames([
        "test_installed_platform_check", "test_linux_window", "test_local_network", "test_offline_storage",
    ])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return int(not result.wasSuccessful() or bool(result.skipped))


if __name__ == "__main__":
    raise SystemExit(main())
