"""Entry point: the desktop window (Windows in Phase 1), or `--check` for a headless startup self-check."""

import argparse
import importlib
import json
import multiprocessing
import os
import sys
from pathlib import Path

# Source layout, or inside the application folder when packaged. Never taken from the environment.
DEFAULT_UI_DIRECTORY = (
    (
        Path(sys.executable).resolve().parents[1] / "Resources" / "ui"
        if sys.platform == "darwin"
        else Path(getattr(sys, "_MEIPASS", "")) / "ui"
    ) if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[2] / "frontend" / "dist"
)

EXIT_OK, EXIT_USAGE, EXIT_STARTUP_FAILED, EXIT_SHUTDOWN_FAILED = 0, 2, 3, 4


# What the person can do, in plain words. The code stays in the message for whoever helps them.
HELP = {
    "already_running": "It is already open. Look for its window, or close it there first.",
    "private_storage_unavailable": "Its data folder holds files that other people on this computer could read or "
                                   "change, so it was not opened. Nothing was deleted. Ask the person who looks after "
                                   "this computer, and tell them the code below.",
    "data_directory_unavailable": "Its data folder could not be used. It must be on a disk of this computer with free "
                                  "space, not on a network or in a synchronised folder.",
    "database_newer": "A newer version of the application has used this data. Install that version again. Nothing was "
                      "changed.",
    "program_files_blocked": "Windows has blocked program files that were downloaded from the Internet. Check where "
                             "the package came from, then unblock the ZIP file (Properties, Unblock) and install it "
                             "again.",
    "dotnet_bridge_failed": "The Windows .NET Framework component could not be loaded.",
}
NO_WINDOW = ("webview_unavailable", "webview_timeout", "webview_guard_failed", "window_failed")


def error_text(code: str, platform: str = sys.platform) -> str:
    """A fixed text for a fixed code; no paths or exception text."""
    advice = HELP.get(code, "")
    if code in NO_WINDOW:
        if platform == "darwin":
            advice = "Check that the macOS WebKit framework is available."
        elif platform.startswith("linux"):
            advice = "Check the display session, GTK 3, WebKit2 4.1 and PyGObject."
        else:
            advice = "Check that the Microsoft Edge WebView2 Runtime is installed."
    return "\n\n".join(filter(None, ("Innovative Office AI could not run.", advice, f"Error code: {code}")))


def _mac_alert(message: str, seconds: float = 0) -> bool:
    """The system's own alert. It needs no window or event loop of the application. 0 seconds: until it is closed."""
    import ctypes

    library = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    library.CFStringCreateWithCString.restype = ctypes.c_void_p
    library.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    library.CFRelease.argtypes = [ctypes.c_void_p]
    library.CFRelease.restype = None
    show = library.CFUserNotificationDisplayAlert
    show.restype = ctypes.c_int32
    show.argtypes = [ctypes.c_double, ctypes.c_ulong, *[ctypes.c_void_p] * 8, ctypes.POINTER(ctypes.c_ulong)]
    heading, _, rest = message.partition("\n\n")
    title, text = (library.CFStringCreateWithCString(None, part.encode(), 0x08000100) for part in (heading, rest))
    try:
        return bool(show(seconds, 0, None, None, None, title, text, None, None, None, ctypes.c_ulong()) == 0)
    finally:
        library.CFRelease(title)
        library.CFRelease(text)


def _gtk_alert(message: str) -> bool:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
    except (ImportError, ValueError):
        return False
    if not Gtk.init_check(None)[0]:
        return False
    heading, _, rest = message.partition("\n\n")
    dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE, text=heading,
                               title="Innovative Office AI")
    dialog.format_secondary_text(rest)
    dialog.run()
    dialog.destroy()
    return True


def show_error(code: str) -> None:
    """Tells the person, in a window of the system, that the application did not start."""
    message = error_text(code)
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Innovative Office AI", 0x10)
        return
    print(message, file=sys.stderr)
    if sys.platform == "darwin":
        _mac_alert(message)
    elif sys.platform.startswith("linux"):
        _gtk_alert(message)


def run_packaged_worker(arguments: list[str]) -> int:
    """Packaged builds only. Runs one allow-listed worker module; anything else is a usage error."""
    from jobs.process_runner import WORKER_MODULES

    if len(arguments) != 1 or arguments[0] not in WORKER_MODULES:
        return EXIT_USAGE
    return int(importlib.import_module(arguments[0]).main())


def main(argv: list[str] | None = None) -> int:
    from core.local_network import install

    install()
    arguments = sys.argv[1:] if argv is None else argv
    # Before argument parsing and Django setup: a worker never opens the database.
    if getattr(sys, "frozen", False) and arguments[:1] == ["--worker"]:
        return run_packaged_worker(arguments[1:])
    parser = argparse.ArgumentParser(prog="ioai_launcher")
    parser.add_argument("--linux-development", action="store_true", help="test GTK with synthetic data")
    parser.add_argument("--check", action="store_true", help="start the local server, verify readiness and stop")
    parser.add_argument("--isolation", action="store_true",
                        help="with --check: also run the protected-area check for PDF and picture files")
    parser.add_argument("--platform-report", action="store_true",
                        help="print what this operating system supports today (no server is started)")
    parser.add_argument("--data-dir", type=Path, help="application data directory")
    parser.add_argument("--ui-dir", type=Path, default=DEFAULT_UI_DIRECTORY, help="compiled UI directory")
    options = parser.parse_args(argv)
    if getattr(sys, "frozen", False) and options.ui_dir != DEFAULT_UI_DIRECTORY:
        # Only the bundled web assets may use the native authenticated relay.
        return EXIT_USAGE
    from core import platform_support

    if options.platform_report:
        print(json.dumps({"platform": platform_support.current(), "capabilities": platform_support.report()}, indent=1))
        return EXIT_OK
    if options.linux_development:
        if (platform_support.current() != platform_support.LINUX or options.check
                or options.ui_dir != DEFAULT_UI_DIRECTORY or options.data_dir is None):
            return EXIT_USAGE
    elif not options.check and not platform_support.can_open_window():
        print(platform_support.refusal_text(), file=sys.stderr)
        return EXIT_USAGE

    # Forced, not defaulted: an inherited variable must not select a debug profile.
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
    import django
    from django.conf import settings

    from core.logging_config import silence_unconfigured_logging
    from ioai_launcher.app_dirs import OVERRIDE_VARIABLE, configured_directory, data_directory

    silence_unconfigured_logging()
    django.setup()
    # The server imports database models, which need Django to be set up first.
    from ioai_launcher.server import LocalServer, StartupError

    try:
        # The command-line option gets the same checks as the environment variable (review L3).
        data = (
            configured_directory(str(options.data_dir.absolute()), dict(os.environ))
            if options.data_dir else data_directory()
        )
    except RuntimeError:
        # A refused configured folder never falls back to another one.
        if options.check:
            print(json.dumps({"ready": False, "error": "data_directory_unavailable"}))
        else:
            show_error("data_directory_unavailable")
        return EXIT_STARTUP_FAILED
    if not options.check:
        if options.linux_development:
            from ioai_launcher.linux_window import run_desktop
        elif sys.platform == "darwin":
            from ioai_launcher.macos import run_desktop
        else:
            from ioai_launcher.shell import run_desktop

        code, failure = run_desktop(data, options.ui_dir)
        if failure:
            show_error(failure)
        return code
    if not options.data_dir and not os.environ.get(OVERRIDE_VARIABLE):
        from core import app_settings
        from ioai_launcher.app_dirs import settings_directory

        app_settings.keep_in(settings_directory())
    server = LocalServer(data, ui_directory=options.ui_dir)
    try:
        session = server.start()
    except StartupError as error:
        print(json.dumps({"ready": False, "error": error.code}))
        return EXIT_STARTUP_FAILED
    # The token is deliberately never printed.
    report = {"ready": True, "host": "127.0.0.1", "port": session.port, "debug": settings.DEBUG,
              "ui_files": server.ui_file_count,
              "startup_seconds": round(server.startup_seconds or 0, 3)}
    if options.isolation:
        from engine import ocr_views, pdf_views

        pdf, ocr = pdf_views.current_pdf_service(), ocr_views.current_ocr_service()
        report["parser_isolation"] = {"pdf": bool(pdf and pdf.enabled), "ocr": bool(ocr and ocr.enabled)}
    report["clean_shutdown"] = server.stop()
    print(json.dumps(report))
    return EXIT_OK if report["clean_shutdown"] else EXIT_SHUTDOWN_FAILED


if __name__ == "__main__":
    # Headless checks also create SQLite, lock and log files that must pass the next startup.
    if sys.platform == "darwin" or sys.platform.startswith("linux"):
        os.umask(0o077)
    multiprocessing.freeze_support()
    sys.exit(main())
