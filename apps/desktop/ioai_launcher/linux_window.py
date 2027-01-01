"""Opt-in GTK development window. Picked files go only to the services and their parser sandbox."""
from __future__ import annotations

import os
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any

from core import runtime
from ioai_launcher.webview_policy import is_app_document


def dialog_folder() -> str:
    documents = Path.home() / "Documents"
    return str(documents if documents.is_dir() else Path.home())

AGENT = "InnovativeOfficeAI-GTK/1.0"


def cookie_for_session(session: runtime.Session, soup: Any) -> Any:
    if runtime.current() is not session:
        raise RuntimeError("inactive session")
    value = runtime.redeem_bootstrap_code(runtime.issue_bootstrap_code(), AGENT)
    if not value:
        raise RuntimeError("session unavailable")
    cookie = soup.Cookie.new(runtime.COOKIE_NAME, value, "127.0.0.1", "/api/v1/", -1)
    cookie.set_http_only(True)
    cookie.set_same_site_policy(soup.SameSitePolicy.STRICT)
    return cookie


def allow_document(uri: str, session: runtime.Session) -> bool:
    return uri.startswith(session.origin + "/") and is_app_document(uri, session.authority)


def _guarded_view(gtk: Any, soup: Any, session: runtime.Session, state: dict[str, bool]) -> Any:
    kit = gtk.webkit

    class Guarded(gtk.BrowserView):
        def __init__(self, window: Any):
            # The base class starts with local, empty HTML. No app URL until the guard is ready.
            super().__init__(window)
            try:
                view = self.webview
                context = view.get_context()
                if not context.is_ephemeral():
                    raise RuntimeError("persistent context")
                self.manager.unregister_script_message_handler("jsBridge")
                settings = view.get_settings()
                settings.set_user_agent(AGENT)
                settings.set_enable_developer_extras(False)
                settings.set_javascript_can_access_clipboard(False)
                settings.set_enable_page_cache(False)
                view.connect("permission-request", self.deny)
                view.connect("load-failed", self.failed)
                context.connect("download-started", lambda _, download: download.cancel())
                self.cookie_manager.add_cookie(cookie_for_session(session, soup), None, self.ready, None)
                gtk.glib.timeout_add_seconds(30, self.timeout)
            except Exception:
                gtk.glib.idle_add(self.abort)

        def abort(self) -> bool:
            state["failed"] = True
            self.window.close()
            return False

        def timeout(self) -> bool:
            if not state["loaded"]:
                self.abort()
            return False

        def failed(self, view: Any, event: Any, uri: str, error: Any) -> bool:
            if uri != "about:blank":
                self.abort()
            return True

        def ready(self, manager: Any, result: Any, *_: Any) -> None:
            try:
                if manager.add_cookie_finish(result) and runtime.current() is session and not state["failed"]:
                    state["ready"] = True
                    self.webview.load_uri(session.origin + "/")
                    return
            except Exception:
                self.abort()
                return
            self.abort()

        def deny(self, view: Any, permission: Any) -> bool:
            permission.deny()
            return True

        def on_js_bridge_call(self, *_: Any) -> None:
            # Never use the pywebview bridge or its injected script.
            return None

        def on_navigation(self, view: Any, decision: Any, kind: Any) -> bool:
            allowed = False
            try:
                if kind == kit.PolicyDecisionType.NAVIGATION_ACTION:
                    action = decision.get_navigation_action()
                    uri = action.get_request().get_uri()
                    allowed = not action.get_frame_name() and (
                        (not state["ready"] and uri == "about:blank")
                        or (state["ready"] and allow_document(uri, session))
                    )
                elif kind == kit.PolicyDecisionType.RESPONSE:
                    uri = decision.get_response().get_uri()
                    allowed = (state["ready"] and allow_document(uri, session)
                               and decision.is_mime_type_supported())
            except Exception:
                allowed = False
            if allowed:
                decision.use()
            else:
                decision.ignore()
            return True

        def on_load_finish(self, view: Any, status: Any) -> None:
            if status == kit.LoadEvent.FINISHED and state["ready"] and allow_document(view.get_uri() or "", session):
                state["loaded"] = True
                view.set_opacity(1.0)
                view.grab_focus()
                self.pywebview_window.events.loaded.set()

    return Guarded


def _show_print_dialog(gtk: Any, payload: bytes) -> None:
    """The desktop's own print dialog. The finished PDF goes to the chosen printer, or to a file, as it is."""
    import tempfile

    dialog = gtk.PrintUnixDialog.new("Print", None)
    dialog.set_manual_capabilities(gtk.PrintCapabilities.GENERATE_PDF)
    try:
        if dialog.run() != gtk.ResponseType.OK:
            return
        printer = dialog.get_selected_printer()
        if printer is None or not printer.accepts_pdf():
            return
        descriptor, name = tempfile.mkstemp(prefix="print-", suffix=".pdf")  # the application's private folder
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
        job = gtk.PrintJob.new("Innovative Office AI", printer, dialog.get_settings(), dialog.get_page_setup())
        job.set_source_file(name)
        job.send(lambda *_: Path(name).unlink(missing_ok=True))
    finally:
        dialog.destroy()


def connect_editor(window: Any, gtk: Any) -> None:
    """Printing, full screen, and the question before unsaved documents are closed."""
    from core import document_views
    from engine import mac_live, pdf_views

    def queue_print(payload: bytes) -> bool:
        if not document_views.dialog_lock.acquire(blocking=False):
            return False

        def show() -> bool:
            try:
                _show_print_dialog(gtk.gtk, payload)
            finally:
                document_views.dialog_lock.release()
            return False

        gtk.glib.idle_add(show)
        return True

    def may_close() -> bool:
        count = mac_live.unsaved()
        if not count:
            return True
        kit = gtk.gtk
        text = "A document has unsaved changes." if count == 1 else f"{count} documents have unsaved changes."
        dialog = kit.MessageDialog(message_type=kit.MessageType.WARNING, buttons=kit.ButtonsType.NONE, text=text)
        dialog.format_secondary_text(
            "Go back and use Save As to keep them. Changes that were autosaved can be restored from Recovery.")
        dialog.add_button("Quit without saving", kit.ResponseType.CLOSE)
        dialog.add_button("Go back", kit.ResponseType.CANCEL)
        dialog.set_default_response(kit.ResponseType.CANCEL)
        try:
            return bool(dialog.run() == kit.ResponseType.CLOSE)
        finally:
            dialog.destroy()

    mac_live.print_pdf = pdf_views.print_pdf = queue_print
    mac_live.toggle_fullscreen = window.toggle_fullscreen
    window.events.closing += may_close


def preview_profile(directory: Path) -> bool:
    """Permit reuse only for our dedicated, private synthetic GTK profile."""
    from core.private_dirs import verify_contents, verify_private_directory
    from ioai_launcher.app_dirs import configured_directory

    try:
        if directory != Path.home() / ".ioai-gtk-preview":
            return not directory.exists() or (directory.is_dir() and not any(directory.iterdir()))
        configured_directory(str(directory), dict(os.environ))
        verify_private_directory(directory)
        marker = directory / ".gtk-preview-v1"
        if not any(directory.iterdir()):
            with marker.open("xb") as handle:
                handle.write(b"IOAI GTK development")
            marker.chmod(0o600)
        verify_contents(directory)
        return (marker.is_file() and marker.stat().st_size == 20
                and marker.read_bytes() == b"IOAI GTK development")
    except (OSError, RuntimeError):
        return False


def run_desktop(data_directory: Path, ui_directory: Path) -> tuple[int, str | None]:
    from ioai_launcher import file_dialogs
    from ioai_launcher.server import LocalServer, StartupError

    if not sys.platform.startswith("linux") or not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        return 5, "webview_unavailable"
    try:
        if version("pywebview") != "6.2.1":
            return 5, "unsupported_window_library"
        import gi

        gi.require_version("WebKit2", "4.1")
        gi.require_version("Soup", "3.0")
        import webview
        from gi.repository import Soup
        from webview.platforms import gtk
    except (ImportError, ValueError, RuntimeError):
        return 5, "webview_unavailable"
    if not preview_profile(data_directory):
        return 3, "data_directory_unavailable"
    server = LocalServer(data_directory, ui_directory=ui_directory)
    try:
        session = server.start()
    except StartupError as error:
        return 3, error.code
    original = gtk.BrowserView
    state = {"ready": False, "loaded": False, "failed": False}
    try:
        gtk.BrowserView = _guarded_view(gtk, Soup, session, state)
        webview.settings.update(ALLOW_DOWNLOADS=False, OPEN_EXTERNAL_LINKS_IN_BROWSER=False,
                                OPEN_DEVTOOLS_IN_DEBUG=False, REMOTE_DEBUGGING_PORT=None)
        window = webview.create_window("Innovative Office AI · Linux development", html="<html></html>",
                                       width=1220, height=700, min_size=(520, 560), text_select=True)
        file_dialogs.connect(window, webview.FileDialog, dialog_folder, both_cases=True)
        connect_editor(window, gtk)
        webview.start(gui="gtk", private_mode=True, debug=False, http_server=False)
    except Exception:
        state["failed"] = True
    finally:
        file_dialogs.disconnect()
        gtk.BrowserView = original
        clean = server.stop()
    if not clean:
        return 4, "shutdown_failed"
    if state["failed"] or not state["loaded"]:
        return 5, "window_failed"
    return 0, None
