"""The native window (pywebview on WebView2), Windows only in Phase 1.

pywebview's JavaScript bridge is not used. In 6.2.1 its dispatcher resolves any dotted attribute name a
page posts, returns Python tracebacks to the page and builds its stubs with `new Function` (blocked by our
CSP). Web messages are therefore disabled and its handler replaced. The launch token never enters
JavaScript: the native layer adds it to the application's own API requests (see webview_policy).

The hooks rely on pywebview internals, so the version is pinned and checked, and a window whose
guards did not install is closed instead of used.
"""

import logging
import os
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import version
from pathlib import Path
from typing import Any

from core import document_views, runtime
from core.document_access import ALLOWED_SUFFIXES, GRANTS
from core.locker import SUFFIX as LOCKED_SUFFIX
from core.locker_views import LOCKABLE
from core.logging_config import log_event
from engine.embed import registry as embed_registry
from engine.embed.views import reset_manager
from engine.extract import SUFFIXES as TEXT_SUFFIXES
from engine.pdf import IMAGE_SUFFIXES
from ioai_launcher import webview_policy, window_failure
from ioai_launcher.profile_dirs import ProfileDirectory, remove_stale_profiles
from ioai_launcher.server import LocalServer, StartupError

logger = logging.getLogger("ioai.shell")

SUPPORTED_PYWEBVIEW = "6.2.1"
TITLE = "Innovative Office AI"
GUARD_TIMEOUT_SECONDS = 30.0
EXIT_OK, EXIT_STARTUP_FAILED, EXIT_SHUTDOWN_FAILED, EXIT_WINDOW_FAILED = 0, 3, 4, 5


@dataclass
class ShellState:
    started_ns: int
    installed: threading.Event = field(default_factory=threading.Event)
    # Set when guard installation has either succeeded or failed.
    settled: threading.Event = field(default_factory=threading.Event)
    failure: str | None = None
    blocked: Counter[str] = field(default_factory=Counter)
    credentials_attached: int = 0
    settings: dict[str, bool] = field(default_factory=dict)
    timings_ms: dict[str, float] = field(default_factory=dict)
    window: Any = None
    # The WinForms WebView2 control, for UI-thread diagnostics by the native test harness.
    control: Any = None

    def mark(self, name: str) -> None:
        if name not in self.timings_ms:
            self.timings_ms[name] = (time.perf_counter_ns() - self.started_ns) / 1e6
            log_event(logger, f"window.{name}", duration_ms=self.timings_ms[name])

    def block(self, kind: str) -> None:
        self.blocked[kind] += 1
        log_event(logger, "webview_blocked", logging.WARNING, error_code=kind, count=self.blocked[kind])


Inspector = Callable[[ShellState, runtime.Session], None]


def _install_guards(browser: Any, session: runtime.Session, state: ShellState) -> None:
    """Runs on the UI thread inside WebView2 initialisation, before the first navigation is processed."""
    from Microsoft.Web.WebView2.Core import (
        CoreWebView2PermissionState,
        CoreWebView2WebResourceContext,
    )

    core = browser.webview.CoreWebView2
    settings = core.Settings
    wanted = {
        "IsWebMessageEnabled": False,
        "AreHostObjectsAllowed": False,
        "AreDevToolsEnabled": False,
        "AreDefaultContextMenusEnabled": False,
        "AreDefaultScriptDialogsEnabled": False,
        "AreBrowserAcceleratorKeysEnabled": False,
        "IsPasswordAutosaveEnabled": False,
        "IsGeneralAutofillEnabled": False,
        # SmartScreen reputation checks send addresses to an online service.
        "IsReputationCheckingRequired": False,
    }
    for name, value in wanted.items():
        setattr(settings, name, value)
        state.settings[name] = bool(getattr(settings, name))
    if any(state.settings[name] != value for name, value in wanted.items()):
        raise RuntimeError("a WebView2 setting was not applied")

    def navigation_starting(_: Any, args: Any) -> None:
        if not webview_policy.is_app_document(str(args.Uri), session.authority):
            args.Cancel = True
            state.block("navigation")

    def frame_navigation_starting(_: Any, args: Any) -> None:
        args.Cancel = True
        state.block("frame")

    def permission_requested(_: Any, args: Any) -> None:
        args.State = CoreWebView2PermissionState.Deny
        state.block("permission")

    def external_scheme(_: Any, args: Any) -> None:
        args.Cancel = True
        state.block("external_scheme")

    def navigation_completed(_: Any, args: Any) -> None:
        if args.IsSuccess:
            state.mark("page_loaded")

    script_contexts = [
        (name, getattr(CoreWebView2WebResourceContext, name))
        for name in sorted(webview_policy.CREDENTIAL_CONTEXTS)
    ]

    def resource_requested(sender: Any, args: Any) -> None:
        # Any failure leaves the request without a credential, so it fails closed at the server.
        try:
            request = args.Request
            context = next(
                (name for name, value in script_contexts if args.ResourceContext == value), "other"
            )
            if webview_policy.should_attach_credential(
                str(request.Uri), str(sender.Source), context, session.authority
            ):
                request.Headers.SetHeader("Authorization", f"Bearer {session.token}")
                state.credentials_attached += 1
        except Exception:
            log_event(logger, "credential_hook_failed", logging.ERROR, exc_info=True)

    core.NavigationStarting += navigation_starting
    core.FrameNavigationStarting += frame_navigation_starting
    core.PermissionRequested += permission_requested
    core.LaunchingExternalUriScheme += external_scheme
    core.NavigationCompleted += navigation_completed
    # pywebview has already registered the "*" filter for all resource types.
    core.WebResourceRequested += resource_requested


def _patch_pywebview(session: runtime.Session, state: ShellState) -> None:
    from webview.platforms import edgechromium

    # Untyped on purpose: these assignments replace library methods.
    edge_chrome: Any = edgechromium.EdgeChrome
    original_ready = edge_chrome.on_webview_ready

    def on_webview_ready(self: Any, sender: Any, args: Any) -> None:
        try:
            original_ready(self, sender, args)
            if not args.IsSuccess:
                raise RuntimeError("WebView2 did not initialise")
            _install_guards(self, session, state)
        except Exception:
            state.failure = "webview_guard_failed"
            log_event(logger, "webview_guard_failed", logging.ERROR, exc_info=True)
            self.webview.Dispose()
        else:
            state.control = self.webview
            state.installed.set()
        finally:
            state.settled.set()

    def on_new_window_request(_: Any, __: Any, args: Any) -> None:
        # pywebview would load the address in this window or open an external browser.
        args.set_Handled(True)
        state.block("new_window")

    def on_script_notify(_: Any, __: Any, ___: Any) -> None:
        # Unreachable while web messages are disabled; kept as a second barrier before the dispatcher.
        state.block("web_message")

    edge_chrome.on_webview_ready = on_webview_ready
    edge_chrome.on_new_window_request = on_new_window_request
    edge_chrome.on_script_notify = on_script_notify


def dialog_folder() -> str:
    documents = Path.home() / "Documents"
    return str(documents if documents.is_dir() else Path.home())


def _quiet_library_logging() -> None:
    # pywebview adds a console handler on import that would print unredacted messages.
    library = logging.getLogger("pywebview")
    library.handlers.clear()
    library.propagate = True


def _watch_guards(state: ShellState, timeout: float) -> None:
    state.settled.wait(timeout)
    if not state.installed.is_set():
        state.failure = state.failure or "webview_timeout"
        log_event(logger, "startup_failed", logging.ERROR, error_code=state.failure)
        state.window.destroy()


def run_desktop(
    data_directory: Path,
    ui_directory: Path,
    *,
    inspector: Inspector | None = None,
    guard_timeout: float = GUARD_TIMEOUT_SECONDS,
) -> tuple[int, str | None]:
    """Blocks on the main thread until the window closes. Returns an exit code and a fixed error code.

    `inspector` exists for the native test harness. It can only be passed by Python code in this process;
    no command line option, environment variable or file reaches it.
    """
    state = ShellState(started_ns=time.perf_counter_ns())
    webview_policy.harden_environment(os.environ)
    server = LocalServer(data_directory, ui_directory=ui_directory)
    try:
        session = server.start()
    except StartupError as error:
        return EXIT_STARTUP_FAILED, error.code
    state.mark("server_ready")
    profile: ProfileDirectory | None = None
    code, failure = EXIT_OK, None
    try:
        if version("pywebview") != SUPPORTED_PYWEBVIEW:
            raise StartupError("unsupported_window_library")
        profile_root = data_directory / "webview"
        remove_stale_profiles(profile_root)
        profile = ProfileDirectory(profile_root)

        import webview

        _quiet_library_logging()
        webview.settings["ALLOW_DOWNLOADS"] = False
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
        webview.settings["REMOTE_DEBUGGING_PORT"] = None
        _patch_pywebview(session, state)
        # No js_api and nothing exposed: the page gets no native functions.
        window: Any = webview.create_window(
            TITLE, f"{session.origin}/", width=1280, height=820, min_size=(520, 560), text_select=True
        )
        state.window = window
        window.events.shown += lambda: state.mark("window_shown")

        def pick_document() -> str | None:
            patterns = ";".join(f"*{suffix}" for suffix in ALLOWED_SUFFIXES)
            chosen = window.create_file_dialog(
                webview.FileDialog.OPEN, directory=dialog_folder(), file_types=(f"Documents ({patterns})",)
            )
            return str(chosen[0]) if chosen else None

        def pick_image() -> str | None:
            patterns = ";".join(f"*{suffix}" for suffix in IMAGE_SUFFIXES)
            chosen = window.create_file_dialog(
                webview.FileDialog.OPEN, directory=dialog_folder(), file_types=(f"Pictures ({patterns})",)
            )
            return str(chosen[0]) if chosen else None

        def pick_any() -> str | None:
            patterns = ";".join(f"*{suffix}" for suffix in (*LOCKABLE, LOCKED_SUFFIX))
            chosen = window.create_file_dialog(
                webview.FileDialog.OPEN, directory=dialog_folder(), file_types=(f"Files ({patterns})",)
            )
            return str(chosen[0]) if chosen else None

        def pick_text() -> str | None:
            patterns = ";".join(f"*{suffix}" for suffix in TEXT_SUFFIXES)
            chosen = window.create_file_dialog(
                webview.FileDialog.OPEN, directory=dialog_folder(), file_types=(f"Documents ({patterns})",)
            )
            return str(chosen[0]) if chosen else None

        def pick_signed(suffix: str) -> str | None:
            chosen = window.create_file_dialog(
                webview.FileDialog.OPEN, directory=dialog_folder(), file_types=(f"Signed file (*{suffix})",)
            )
            return str(chosen[0]) if chosen else None

        def pick_destination(suffix: str) -> str | None:
            chosen = window.create_file_dialog(
                webview.FileDialog.SAVE, directory=dialog_folder(), save_filename="Untitled" + suffix,
                file_types=(f"Document (*{suffix})",),
            )
            if not chosen:
                return None
            return str(chosen) if isinstance(chosen, str) else str(chosen[0])

        known_handle: list[int] = []

        def shell_handle() -> int | None:
            """The window's own handle for the editor host, in this process only (never sent to the page)."""
            if not known_handle:
                native = window.native
                value = int(native.Handle.ToInt64()) if native is not None else 0
                if value:
                    known_handle.append(value)
            return known_handle[0] if known_handle else None

        embed_registry.set_shell_window(shell_handle)
        document_views.set_file_picker(pick_document)
        document_views.set_save_picker(pick_destination)
        document_views.set_image_picker(pick_image)
        document_views.set_any_picker(pick_any)
        document_views.set_signed_picker(pick_signed)
        document_views.set_text_picker(pick_text)
        threading.Thread(target=_watch_guards, args=(state, guard_timeout), daemon=True).start()
        if inspector is not None:
            window.events.loaded += lambda: _run_once(state, inspector, session)
        # Forcing the renderer: the legacy MSHTML fallback must never be used.
        webview.start(gui="edgechromium", debug=False, private_mode=True, storage_path=str(profile.path))
        if state.failure or not state.installed.is_set():
            code, failure = EXIT_WINDOW_FAILED, state.failure or "webview_unavailable"
    except StartupError as error:
        code, failure = EXIT_STARTUP_FAILED, error.code
    except Exception as error:
        log_event(logger, "window_failed", logging.ERROR, exc_info=True)
        cause = window_failure.classify(error, window_failure.runtime_library())
        code, failure = EXIT_WINDOW_FAILED, state.failure or cause
    finally:
        reset_manager()  # closes a document that is still open, with its editor
        embed_registry.set_shell_window(None)
        document_views.set_file_picker(None)
        document_views.set_save_picker(None)
        document_views.set_signed_picker(None)
        document_views.set_image_picker(None)
        document_views.set_any_picker(None)
        document_views.set_text_picker(None)
        GRANTS.clear()
        if failure:
            log_event(logger, "startup_failed", logging.ERROR, error_code=failure)
        clean = server.stop()
        if profile is not None:
            profile.close()
    if code == EXIT_OK and not clean:
        return EXIT_SHUTDOWN_FAILED, "shutdown_incomplete"
    return code, failure


_inspector_started = threading.Event()


def _run_once(state: ShellState, inspector: Inspector, session: runtime.Session) -> None:
    # `loaded` fires again after a reload.
    if not _inspector_started.is_set():
        _inspector_started.set()
        threading.Thread(target=inspector, args=(state, session), daemon=True).start()
