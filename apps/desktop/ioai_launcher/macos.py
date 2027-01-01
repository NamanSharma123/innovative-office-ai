"""macOS Cocoa/WebKit desktop shell with native-only authenticated resource loading.

PyWebView's Cocoa backend does not expose subresource request interception. The custom scheme handler
below therefore relays only the compiled UI and /api/v1 requests to the authenticated loopback server,
adding the launch token in native Python. The token is never copied into JavaScript, a URL, or a cookie.
"""

from __future__ import annotations

import concurrent.futures
import http.client
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from core.logging_config import log_event
from core.runtime import Session

logger = logging.getLogger("ioai.macos")
_ready_noted = threading.Event()


def _prepare_engine() -> None:
    """Checks the engine before the first document is opened. Starts nothing; opening repeats what is needed."""
    from engine import mac_documents

    try:
        mac_documents.ensure_engine(mac_documents.paths()[1])
    except (OSError, ValueError, subprocess.SubprocessError):
        log_event(logger, "engine_not_prepared", logging.WARNING)


def _note_ready() -> None:
    """Once per launch: the time from the start of the process to the first answer the dashboard received."""
    if not _ready_noted.is_set():
        _ready_noted.set()
        import psutil

        timer = threading.Timer(3, _prepare_engine)  # after the first screen, so that it does not slow it down
        timer.daemon = True
        timer.start()
        log_event(logger, "dashboard_ready", duration_ms=round((time.time() - psutil.Process().create_time()) * 1000))


TITLE = "Innovative Office AI"
SCHEME = "ioaiapp"
APP_HOST = "app"
APP_BOUND_SCHEME = f"{SCHEME}:"
APP_PATHS = frozenset({"/", "/app", "/app/"})
APP_HASH_ROUTES = frozenset(
    {
        "home",
        "recent",
        "writer",
        "sheets",
        "slides",
        "templates",
        "pdf",
        "ocr",
        "locker",
        "ai",
        "translator",
        "formula",
        "recovery",
        "macros",
        "jobs",
        "settings",
    }
)
MAX_REQUEST_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 32 * 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 60
_ASSET_NAME = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")
_RESPONSE_HEADERS = frozenset(
    {
        "cache-control",
        "content-length",
        "content-security-policy",
        "content-type",
        "cross-origin-opener-policy",
        "cross-origin-resource-policy",
        "referrer-policy",
        "server-timing",
        "x-content-type-options",
        "x-dns-prefetch-control",
        "x-frame-options",
        "x-request-id",
    }
)


class NativeRequestError(ValueError):
    """A fixed, user-safe reason a WebKit resource request was refused."""


@dataclass(frozen=True)
class NativeResponse:
    status: int
    headers: dict[str, str]
    body: bytes


@dataclass
class _ActiveRequest:
    task: Any
    cancelled: threading.Event
    connection: http.client.HTTPConnection | None = None
    route: str = "other"
    status: int = 0


def is_application_navigation(url: str) -> bool:
    """Allow only the native application root; hash routes are client-side navigation."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (
        parts.scheme == SCHEME
        and parts.netloc == APP_HOST
        and parts.path in APP_PATHS
        and not parts.query
        and (not parts.fragment or parts.fragment.removeprefix("/") in APP_HASH_ROUTES)
        and parts.username is None
        and parts.password is None
    )


def _route(url: str, method: str) -> tuple[str, bool]:
    """Return (path, is_api) after restricting WebKit to the UI bundle or authenticated API."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise NativeRequestError("invalid_url") from error
    if (
        parts.scheme != SCHEME
        or parts.netloc != APP_HOST
        or parts.username is not None
        or parts.password is not None
        or port is not None
        or parts.query
        or "%" in parts.path
        or "\\" in parts.path
        or (
            parts.fragment
            and (
                parts.path not in APP_PATHS
                or parts.fragment.removeprefix("/") not in APP_HASH_ROUTES
            )
        )
        or any(part in {".", ".."} for part in parts.path.split("/"))
        or method not in {"GET", "HEAD", "POST"}
    ):
        raise NativeRequestError("request_refused")

    path = parts.path
    if path in APP_PATHS and method in {"GET", "HEAD"}:
        return path, False
    if path.startswith("/assets/") and method in {"GET", "HEAD"}:
        name = path.removeprefix("/assets/")
        if name and "/" not in name and all(char in _ASSET_NAME for char in name):
            return path, False
        raise NativeRequestError("request_refused")
    if path.startswith("/api/v1/") and path.endswith("/") and "//" not in path and all(path.strip("/").split("/")):
        return path, True
    raise NativeRequestError("request_refused")


class MacWebKitTransport:
    """Restrictive native proxy from the custom WebKit scheme to one launch's loopback server."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def request(
        self,
        url: str,
        method: str,
        request_headers: dict[str, str],
        body: bytes,
        *,
        connection: http.client.HTTPConnection | None = None,
    ) -> NativeResponse:
        path, is_api = _route(url, method)
        if len(body) > MAX_REQUEST_BYTES or (method in {"GET", "HEAD"} and body):
            raise NativeRequestError("request_too_large")
        if method == "POST" and not is_api:
            raise NativeRequestError("request_refused")
        content_type = next(
            (value for key, value in request_headers.items() if key.lower() == "content-type"), ""
        )
        if body and (not is_api or content_type.split(";", 1)[0].strip().lower() != "application/json"):
            raise NativeRequestError("request_refused")

        headers = {"Host": self._session.authority, "Connection": "close"}
        accept = next((value for key, value in request_headers.items() if key.lower() == "accept"), "")
        if accept in {"application/json", "*/*", "text/html", "text/css", "text/javascript", "image/*"}:
            headers["Accept"] = accept
        if content_type and is_api:
            headers["Content-Type"] = content_type
        if is_api:
            headers["Authorization"] = f"Bearer {self._session.token}"
            headers["Origin"] = self._session.origin

        owned_connection = connection is None
        http_connection = connection or http.client.HTTPConnection(
            "127.0.0.1", self._session.port, timeout=REQUEST_TIMEOUT_SECONDS
        )
        try:
            http_connection.request(method, path, body=body if method == "POST" else None, headers=headers)
            response = http_connection.getresponse()
            if 300 <= response.status < 400:
                raise NativeRequestError("redirect_refused")
            payload = response.read(MAX_RESPONSE_BYTES + 1)
            if len(payload) > MAX_RESPONSE_BYTES:
                raise NativeRequestError("response_too_large")
            safe_headers = {
                key: value
                for key, value in response.getheaders()
                if key.lower() in _RESPONSE_HEADERS
            }
            return NativeResponse(response.status, safe_headers, payload)
        except (OSError, http.client.HTTPException) as error:
            raise NativeRequestError("loopback_unavailable") from error
        finally:
            if owned_connection:
                http_connection.close()


def _make_scheme_handler(transport: MacWebKitTransport) -> Any:
    """Build a PyObjC WKURLSchemeHandler lazily so platform-independent policy stays importable."""
    import Foundation
    import WebKit
    from objc import python_method
    from objc import super as objc_super

    class NativeSchemeHandler(Foundation.NSObject, protocols=[WebKit.WKURLSchemeHandler]):
        def init(self) -> Any:
            self = objc_super(NativeSchemeHandler, self).init()
            if self is None:
                return None
            self._transport = transport
            self._lock = threading.Lock()
            self._active: dict[int, _ActiveRequest] = {}
            self._closed = False
            self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="ioai-webkit")
            return self

        def webView_startURLSchemeTask_(self, web_view: Any, task: Any) -> None:
            key = id(task)
            active = _ActiveRequest(task, threading.Event())
            with self._lock:
                if self._closed:
                    return
                self._active[key] = active
            log_event(logger, "scheme_task_started")
            self._executor.submit(self._load, key, active)

        def webView_stopURLSchemeTask_(self, web_view: Any, task: Any) -> None:
            with self._lock:
                active = self._active.pop(id(task), None)
            if active is not None:
                active.cancelled.set()
                if active.connection is not None:
                    active.connection.close()

        @python_method
        def _load(self, key: int, active: _ActiveRequest) -> None:
            task = active.task
            try:
                request = task.request()
                url = str(request.URL().absoluteString())
                method = str(request.HTTPMethod() or "GET").upper()
                stream = request.HTTPBodyStream()
                if stream is not None:
                    raise NativeRequestError("request_refused")
                raw_body = request.HTTPBody()
                body = bytes(raw_body) if raw_body is not None else b""
                raw_headers = request.allHTTPHeaderFields() or {}
                request_headers = {str(name): str(value) for name, value in dict(raw_headers).items()}
                path, is_api = _route(url, method)
                route = "api" if is_api else ("asset" if path.startswith("/assets/") else "app")
                if len(body) > MAX_REQUEST_BYTES or (method in {"GET", "HEAD"} and body):
                    raise NativeRequestError("request_too_large")
                if method == "POST" and not is_api:
                    raise NativeRequestError("request_refused")

                active.connection = http.client.HTTPConnection(
                    "127.0.0.1", self._transport._session.port,
                    timeout=900 if path in {"/api/v1/macos/workspace/", "/api/v1/macos/live/"}
                    else REQUEST_TIMEOUT_SECONDS,
                )
                result = self._transport.request(
                    url,
                    method,
                    request_headers,
                    body,
                    connection=active.connection,
                )
                active.route = route
                active.status = result.status
                if active.cancelled.is_set():
                    return
                response = Foundation.NSHTTPURLResponse.alloc().initWithURL_statusCode_HTTPVersion_headerFields_(
                    request.URL(), result.status, "HTTP/1.1", result.headers
                )
                payload = Foundation.NSData.dataWithBytes_length_(result.body, len(result.body))
                from PyObjCTools import AppHelper

                AppHelper.callAfter(self._finish, key, active, response, payload)
            except Exception as error:
                log_event(
                    logger,
                    "scheme_task_failed",
                    logging.ERROR,
                    error_code="request_refused" if isinstance(error, NativeRequestError) else "scheme_error",
                )
                from PyObjCTools import AppHelper

                error = Foundation.NSError.errorWithDomain_code_userInfo_(
                    Foundation.NSURLErrorDomain, Foundation.NSURLErrorCannotConnectToHost, None
                )
                AppHelper.callAfter(self._fail, key, active, error)

        @python_method
        def _finish(self, key: int, active: _ActiveRequest, response: Any, payload: Any) -> None:
            with self._lock:
                current = self._active.pop(key, None)
            if current is not active or active.cancelled.is_set():
                return
            active.task.didReceiveResponse_(response)
            active.task.didReceiveData_(payload)
            active.task.didFinish()
            log_event(logger, "scheme_task_finished", status=active.status, route=active.route)
            if active.route == "api" and active.status == 200:
                _note_ready()

        @python_method
        def _fail(self, key: int, active: _ActiveRequest, error: Any) -> None:
            with self._lock:
                current = self._active.pop(key, None)
            if current is active and not active.cancelled.is_set():
                active.task.didFailWithError_(error)

        @python_method
        def shutdown(self) -> None:
            with self._lock:
                self._closed = True
                active_requests = list(self._active.values())
                self._active.clear()
            for active in active_requests:
                active.cancelled.set()
                if active.connection is not None:
                    active.connection.close()
            self._executor.shutdown(wait=True, cancel_futures=True)

    return NativeSchemeHandler.alloc().init()


def _install_cocoa_guards(handler: Any) -> Any:
    """Install fail-closed native routing and return a restoration callback for in-process restarts."""
    import Foundation
    import objc
    import WebKit
    from webview.platforms import cocoa

    previous_transport_security = cocoa.info.get("NSAppTransportSecurity")
    previous_app_bound_domains = cocoa.info.get("WKAppBoundDomains")
    # PyWebView 6.2.1's Cocoa import enables arbitrary ATS loads to support HTTP pages. This app uses a
    # registered custom scheme and a native loopback relay, so remove that broad exception immediately.
    cocoa.info["NSAppTransportSecurity"] = {"NSAllowsArbitraryLoads": Foundation.NO}
    # WebKit represents app-bound custom schemes as a scheme followed by a colon.
    # Listing only the URL host here leaves ioaiapp://app outside the app-bound set.
    cocoa.info["WKAppBoundDomains"] = [APP_BOUND_SCHEME]

    base_host = cocoa.BrowserView.WebKitHost
    from objc import super as objc_super

    class GuardedWebKitHost(base_host):
        def initWithFrame_configuration_(self, frame: Any, configuration: Any) -> Any:
            configuration.setLimitsNavigationsToAppBoundDomains_(True)
            configuration.setURLSchemeHandler_forURLScheme_(handler, SCHEME)
            scheme_registered = configuration.urlSchemeHandlerForURLScheme_(SCHEME) is not None
            app_bound = APP_BOUND_SCHEME in cocoa.info.get("WKAppBoundDomains", [])
            log_event(
                logger,
                "webkit_configured",
                status=(1 if configuration.limitsNavigationsToAppBoundDomains() else 0)
                | (2 if scheme_registered else 0)
                | (4 if app_bound else 0),
            )
            # PyWebView's base methods call super(BrowserView.WebKitHost, self). Keep the
            # original class visible before super initialization triggers addSubview_ callbacks.
            cocoa.BrowserView.WebKitHost = base_host
            return objc_super(GuardedWebKitHost, self).initWithFrame_configuration_(frame, configuration)

    delegate_class = cocoa.BrowserView.BrowserDelegate
    bridge_class = cocoa.BrowserView.JSBridge

    class GuardedBrowserDelegate(delegate_class):
        @objc.typedSelector(b"v@:@@@?")
        def webView_decidePolicyForNavigationAction_decisionHandler_(
            self, web_view: Any, action: Any, decision_handler: Any
        ) -> None:
            request = action.request()
            url = str(request.URL().absoluteString())
            allowed = is_application_navigation(url)
            decision_handler(
                WebKit.WKNavigationActionPolicyAllow if allowed else WebKit.WKNavigationActionPolicyCancel
            )
            log_event(
                logger,
                "navigation_policy",
                status=1 if allowed else 0,
                route="app" if allowed else "other",
            )

        def webView_didStartProvisionalNavigation_(self, web_view: Any, navigation: Any) -> None:
            log_event(logger, "navigation_started", route="app")

        def webView_didCommitNavigation_(self, web_view: Any, navigation: Any) -> None:
            log_event(logger, "navigation_committed", route="app")

        def webView_didFinishNavigation_(self, web_view: Any, navigation: Any) -> None:
            objc_super(GuardedBrowserDelegate, self).webView_didFinishNavigation_(web_view, navigation)
            # PyWebView first attaches the WKWebView in the superclass callback above.
            try:
                _prepare_content_view(web_view)
            except Exception:
                log_event(logger, "window_layout_failed", logging.WARNING, exc_info=True)
            log_event(logger, "navigation_finished", route="app")

        def webView_didFailProvisionalNavigation_withError_(
            self, web_view: Any, navigation: Any, error: Any
        ) -> None:
            _log_navigation_error(error)

        def webView_didFailNavigation_withError_(self, web_view: Any, navigation: Any, error: Any) -> None:
            _log_navigation_error(error)

        def webViewWebContentProcessDidTerminate_(self, web_view: Any) -> None:
            log_event(logger, "web_content_process_terminated", logging.ERROR, route="app")

        def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(
            self, web_view: Any, configuration: Any, action: Any, features: Any
        ) -> Any:
            return None

    class DisabledJSBridge(bridge_class):
        def userContentController_didReceiveScriptMessage_(self, controller: Any, message: Any) -> None:
            # PyWebView installs this handler even with js_api=None. No JavaScript-to-Python call is allowed.
            return None

    cocoa.BrowserView.WebKitHost = GuardedWebKitHost
    cocoa.BrowserView.BrowserDelegate = GuardedBrowserDelegate
    cocoa.BrowserView.JSBridge = DisabledJSBridge

    def restore() -> None:
        cocoa.BrowserView.WebKitHost = base_host
        cocoa.BrowserView.BrowserDelegate = delegate_class
        cocoa.BrowserView.JSBridge = bridge_class
        if previous_transport_security is None:
            cocoa.info.pop("NSAppTransportSecurity", None)
        else:
            cocoa.info["NSAppTransportSecurity"] = previous_transport_security
        if previous_app_bound_domains is None:
            cocoa.info.pop("WKAppBoundDomains", None)
        else:
            cocoa.info["WKAppBoundDomains"] = previous_app_bound_domains

    return restore


def _log_navigation_error(error: Any) -> None:
    """Record only bounded WebKit error metadata, never a URL or document/page content."""
    domain = str(error.domain())
    error_code = "url_error" if domain == "NSURLErrorDomain" else "webkit_error"
    log_event(logger, "navigation_failed", logging.ERROR, route="app", status=int(error.code()), error_code=error_code)


def _print_operation(payload: bytes) -> Any:
    import AppKit
    import Quartz
    from Foundation import NSData

    data = NSData.dataWithBytes_length_(payload, len(payload))
    pdf = Quartz.PDFDocument.alloc().initWithData_(data)
    if pdf is None or not pdf.pageCount():
        return None
    operation = pdf.printOperationForPrintInfo_scalingMode_autoRotate_(
        AppKit.NSPrintInfo.sharedPrintInfo().copy(), Quartz.kPDFPrintPageScaleDownToFit, True,
    )
    if operation is not None:
        operation.setShowsPrintPanel_(True)
    return operation


def _queue_print(payload: bytes) -> bool:
    from PyObjCTools import AppHelper

    from core import document_views

    if not document_views.dialog_lock.acquire(blocking=False):
        return False

    def show() -> None:
        try:
            operation = _print_operation(payload)
            if operation is not None:
                operation.runOperation()
        finally:
            document_views.dialog_lock.release()

    try:
        AppHelper.callAfter(show)
    except RuntimeError:
        document_views.dialog_lock.release()
        return False
    return True


def _may_close() -> bool:
    """Asks before unsaved documents are closed with the window. Runs on the main thread, for both Close and Quit."""
    from engine import mac_live

    count = mac_live.unsaved()
    return count == 0 or _close_anyway(count)


def _close_anyway(count: int) -> bool:
    import AppKit

    alert = AppKit.NSAlert.alloc().init()
    alert.setAlertStyle_(AppKit.NSAlertStyleWarning)
    alert.setMessageText_(
        "A document has unsaved changes." if count == 1 else f"{count} documents have unsaved changes."
    )
    alert.setInformativeText_(
        "Go back and use Save As to keep them. Changes that were autosaved can be restored from Recovery."
    )
    # The first button answers the Return key, so it is the one that loses nothing.
    alert.addButtonWithTitle_("Go back")
    alert.addButtonWithTitle_("Quit without saving")
    return bool(alert.runModal() == AppKit.NSAlertSecondButtonReturn)


def _register_file_pickers(window: Any, webview: Any) -> None:
    from core import document_views
    from core.document_access import ALLOWED_SUFFIXES
    from core.locker import SUFFIX as LOCKED_SUFFIX
    from core.locker_views import LOCKABLE
    from engine import mac_live, pdf_views
    from engine.pdf import IMAGE_SUFFIXES
    from engine.translate import DOCUMENT_SUFFIXES

    documents = Path.home() / "Documents"
    directory = documents if documents.is_dir() else Path.home()

    def pick(suffixes: tuple[str, ...]) -> str | None:
        patterns = ";".join(f"*{suffix}" for suffix in suffixes)
        chosen = window.create_file_dialog(
            webview.FileDialog.OPEN, directory=str(directory), file_types=(f"Files ({patterns})",)
        )
        return str(chosen[0]) if chosen else None

    def pick_many(suffixes: tuple[str, ...]) -> list[str]:
        patterns = ";".join(f"*{suffix}" for suffix in suffixes)
        chosen = window.create_file_dialog(
            webview.FileDialog.OPEN, directory=str(directory), allow_multiple=True,
            file_types=(f"Files ({patterns})",),
        )
        return [str(item) for item in chosen or ()]

    def save(suffix: str, name: str = "Untitled") -> str | None:
        chosen = window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(directory),
            save_filename=name + suffix,
            file_types=(f"Document (*{suffix})",),
        )
        if not chosen:
            return None
        return str(chosen) if isinstance(chosen, str) else str(chosen[0])

    mac_live.print_pdf = pdf_views.print_pdf = _queue_print
    document_views.set_file_picker(lambda: pick(ALLOWED_SUFFIXES))
    document_views.set_save_picker(save)
    document_views.set_image_picker(lambda: pick(IMAGE_SUFFIXES))
    document_views.set_media_picker(lambda: pick(mac_live.MEDIA_SUFFIXES))
    mac_live.toggle_fullscreen = window.toggle_fullscreen
    document_views.set_any_picker(lambda: pick((*LOCKABLE, LOCKED_SUFFIX)))
    document_views.set_many_picker(lambda: pick_many(LOCKABLE))
    document_views.set_text_picker(lambda: pick((".txt",)))
    document_views.set_translation_picker(lambda: pick(DOCUMENT_SUFFIXES))
    document_views.set_signed_picker(lambda suffix: pick((suffix,)))


_MIN_CONTENT = (520, 560)
# An ordinary titled window: the system draws and handles its close, minimise and zoom buttons.
WINDOW_OPTIONS: dict[str, Any] = {
    "width": 1280, "height": 820, "min_size": _MIN_CONTENT, "text_select": True, "confirm_close": False,
}


def _prepare_content_view(view: Any) -> None:
    """Size the usable WebKit area independently of Cocoa's title bar."""
    native = view.window()
    # PyWebView configures a frame minimum, which takes precedence over contentMinSize.
    minimum = native.frameRectForContentRect_(((0, 0), _MIN_CONTENT))
    native.setMinSize_(minimum.size)
    screen = native.screen()
    if screen is not None:
        visible = screen.visibleFrame()
        frame = native.frame()
        for axis, dimension in (("x", "width"), ("y", "height")):
            size = min(getattr(frame.size, dimension), getattr(visible.size, dimension))
            low = getattr(visible.origin, axis)
            high = low + getattr(visible.size, dimension) - size
            setattr(frame.size, dimension, size)
            setattr(frame.origin, axis, max(low, min(getattr(frame.origin, axis), high)))
        native.setFrame_display_(frame, True)
    native.makeFirstResponder_(view)


def _queue_native_application_load(window: Any) -> None:
    """Load the app-owned scheme directly in WKWebView, bypassing PyWebView's local-file URL server."""
    import Foundation
    from PyObjCTools import AppHelper
    from webview.platforms import cocoa

    def load() -> None:
        browser = cocoa.BrowserView.instances.get(window.uid)
        native_web_view = getattr(browser, "webview", None)
        if native_web_view is None:
            log_event(logger, "native_load_failed", logging.ERROR, error_code="webview_unavailable")
            return
        url = Foundation.NSURL.URLWithString_(f"{SCHEME}://{APP_HOST}/app")
        request = Foundation.NSURLRequest.requestWithURL_(url)
        native_web_view.loadRequest_(request)
        log_event(logger, "native_load_requested", route="app")

    AppHelper.callAfter(load)


def run_desktop(data_directory: Path, ui_directory: Path) -> tuple[int, str | None]:
    """Launch the Cocoa-native PyWebView window and keep the existing loopback backend lifecycle."""
    if sys.platform != "darwin":
        return 2, "unsupported_platform"
    if threading.current_thread() is not threading.main_thread():
        return 3, "main_thread_required"

    from core import document_views
    from core.document_access import GRANTS
    from core.private_dirs import ensure_private_directory
    from engine.embed.registry import set_shell_window
    from engine.embed.views import reset_manager
    from ioai_launcher.app_dirs import cache_directory, log_directory, temporary_directory
    from ioai_launcher.run_temp import open_run_folder, remove_leftovers
    from ioai_launcher.server import LocalServer, StartupError

    previous_umask = os.umask(0o077)
    previous_tempdir = tempfile.tempdir
    previous_tmpdir = os.environ.get("TMPDIR")
    try:
        ensure_private_directory(cache_directory())
        parent = ensure_private_directory(temporary_directory())
        remove_leftovers(parent)
        temp = run_folder = open_run_folder(parent)
        tempfile.tempdir = str(temp)
        os.environ["TMPDIR"] = str(temp)
    except OSError:
        tempfile.tempdir = previous_tempdir
        if previous_tmpdir is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = previous_tmpdir
        os.umask(previous_umask)
        return 3, "private_storage_unavailable"

    server = LocalServer(data_directory, ui_directory=ui_directory, logs_directory=log_directory())
    try:
        session = server.start()
    except StartupError as error:
        tempfile.tempdir = previous_tempdir
        if previous_tmpdir is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = previous_tmpdir
        os.umask(previous_umask)
        return 3, error.code

    handler: Any = None
    restore: Any = None
    failure: str | None = None
    code = 0
    try:
        from importlib.metadata import version

        if version("pywebview") != "6.2.1":
            raise StartupError("unsupported_window_library")
        import webview

        webview_logger = logging.getLogger("pywebview")
        webview_logger.handlers.clear()
        webview_logger.propagate = True

        handler = _make_scheme_handler(MacWebKitTransport(session))
        restore = _install_cocoa_guards(handler)
        webview.settings["ALLOW_DOWNLOADS"] = False
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
        webview.settings["REMOTE_DEBUGGING_PORT"] = None
        window: Any = webview.create_window(
            TITLE,
            **WINDOW_OPTIONS,
        )
        _register_file_pickers(window, webview)
        set_shell_window(None)
        def window_shown() -> None:
            log_event(logger, "window_shown")
            _queue_native_application_load(window)

        window.events.shown += window_shown
        # pywebview keeps the window open when a handler returns False.
        window.events.closing += _may_close
        webview.start(gui="cocoa", debug=False, private_mode=True, http_server=False)
    except StartupError as error:
        code, failure = 3, error.code
    except Exception:
        log_event(logger, "window_failed", logging.ERROR, exc_info=True)
        code, failure = 5, "window_failed"
    finally:
        tempfile.tempdir = previous_tempdir
        if previous_tmpdir is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = previous_tmpdir
        os.umask(previous_umask)
        reset_manager()
        set_shell_window(None)
        from engine import mac_live, pdf_views

        mac_live.print_pdf = pdf_views.print_pdf = None
        document_views.set_file_picker(None)
        document_views.set_save_picker(None)
        document_views.set_signed_picker(None)
        document_views.set_image_picker(None)
        document_views.set_any_picker(None)
        document_views.set_many_picker(None)
        document_views.set_text_picker(None)
        document_views.set_translation_picker(None)
        GRANTS.clear()
        if handler is not None:
            handler.shutdown()
        if restore is not None:
            restore()
        clean = server.stop()
        shutil.rmtree(run_folder, ignore_errors=True)
    if code == 0 and not clean:
        return 4, "shutdown_incomplete"
    return code, failure
