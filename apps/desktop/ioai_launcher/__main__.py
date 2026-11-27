"""Entry point: the desktop window (Windows in Phase 1), or `--check` for a headless startup self-check."""

import argparse
import json
import multiprocessing
import os
import sys
from pathlib import Path

# Source layout; the packaged location is decided with packaging (P1-14). Never taken from the environment.
DEFAULT_UI_DIRECTORY = Path(__file__).resolve().parents[2] / "frontend" / "dist"

EXIT_OK, EXIT_USAGE, EXIT_STARTUP_FAILED, EXIT_SHUTDOWN_FAILED = 0, 2, 3, 4


def show_error(code: str) -> None:
    """A native message with a fixed code; no paths or exception text."""
    message = f"Innovative Office AI could not run.\n\nError code: {code}"
    if code in ("webview_unavailable", "webview_timeout", "webview_guard_failed", "window_failed"):
        message += "\n\nCheck that the Microsoft Edge WebView2 Runtime is installed."
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Innovative Office AI", 0x10)
    else:
        print(message, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ioai_launcher")
    parser.add_argument("--check", action="store_true", help="start the local server, verify readiness and stop")
    parser.add_argument("--data-dir", type=Path, help="application data directory")
    parser.add_argument("--ui-dir", type=Path, default=DEFAULT_UI_DIRECTORY, help="compiled UI directory")
    options = parser.parse_args(argv)
    if not options.check and sys.platform != "win32":
        print("The application window is only implemented for Windows. Use --check.", file=sys.stderr)
        return EXIT_USAGE

    # Forced, not defaulted: an inherited variable must not select a debug profile.
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
    import django
    from django.conf import settings

    from core.logging_config import silence_unconfigured_logging
    from ioai_launcher.app_dirs import data_directory

    silence_unconfigured_logging()
    django.setup()
    # The server imports database models, which need Django to be set up first.
    from ioai_launcher.server import LocalServer, StartupError

    if not options.check:
        from ioai_launcher.shell import run_desktop

        code, failure = run_desktop(options.data_dir or data_directory(), options.ui_dir)
        if failure:
            show_error(failure)
        return code
    server = LocalServer(options.data_dir or data_directory(), ui_directory=options.ui_dir)
    try:
        session = server.start()
    except StartupError as error:
        print(json.dumps({"ready": False, "error": error.code}))
        return EXIT_STARTUP_FAILED
    # The token is deliberately never printed.
    report = {"ready": True, "host": "127.0.0.1", "port": session.port, "debug": settings.DEBUG,
              "ui_files": server.ui_file_count,
              "startup_seconds": round(server.startup_seconds or 0, 3)}
    report["clean_shutdown"] = server.stop()
    print(json.dumps(report))
    return EXIT_OK if report["clean_shutdown"] else EXIT_SHUTDOWN_FAILED


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
