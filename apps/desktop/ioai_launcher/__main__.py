"""Entry point. Until the window exists (P1-08), only the startup self-check is offered."""

import argparse
import json
import multiprocessing
import os
import sys
from pathlib import Path

EXIT_OK, EXIT_USAGE, EXIT_STARTUP_FAILED, EXIT_SHUTDOWN_FAILED = 0, 2, 3, 4


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ioai_launcher")
    parser.add_argument("--check", action="store_true", help="start the local server, verify readiness and stop")
    parser.add_argument("--data-dir", type=Path, help="application data directory")
    options = parser.parse_args(argv)
    if not options.check:
        print("The application window is not implemented yet. Use --check.", file=sys.stderr)
        return EXIT_USAGE

    # Forced, not defaulted: an inherited variable must not select a debug profile.
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
    import django
    from django.conf import settings

    from core.logging_config import silence_unconfigured_logging
    from ioai_launcher.app_dirs import data_directory
    from ioai_launcher.server import LocalServer, StartupError

    silence_unconfigured_logging()
    django.setup()
    server = LocalServer(options.data_dir or data_directory())
    try:
        session = server.start()
    except StartupError as error:
        print(json.dumps({"ready": False, "error": error.code}))
        return EXIT_STARTUP_FAILED
    # The token is deliberately never printed.
    report = {"ready": True, "host": "127.0.0.1", "port": session.port, "debug": settings.DEBUG,
              "startup_seconds": round(server.startup_seconds or 0, 3)}
    report["clean_shutdown"] = server.stop()
    print(json.dumps(report))
    return EXIT_OK if report["clean_shutdown"] else EXIT_SHUTDOWN_FAILED


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
