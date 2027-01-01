"""Loopback trust boundary (threat model SR-01, SR-02, SR-03, SR-05, SR-20).

Every path requires a credential. The one exception is GET/HEAD for the exact paths of the compiled UI shell
(core.ui_assets), which still pass the Host, method, Origin and size checks and are never marked authenticated.
Authentication is a bearer header (the Windows shell adds it natively) or, where a web view cannot add headers, a cookie
session created once by `/launch?code=` (ADR 0010 D1). A cookie can be attached by a browser to a forged request, so a
cookie session is accepted only with the fixed request header below (a cross-site page cannot send it: no CORS
preflight is ever approved), SameSite=Strict, the Host and Origin checks, and a matching client fingerprint.
"""

import logging
import threading
import time
from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

from core import runtime, ui_assets
from core.errors import error_response
from core.logging_config import log_event
from core.request_context import assign_request_id

logger = logging.getLogger("ioai.security")

AUTHENTICATED_KEY = "ioai.authenticated"
SAFE_METHODS = frozenset({"GET", "HEAD"})
ALLOWED_METHODS = SAFE_METHODS | {"POST"}
METRICS_PATH = "/metrics"
LAUNCH_PATH = "/launch"
CSRF_META = "HTTP_X_IOAI_REQUEST"

CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "media-src blob:",  # a recording from the open presentation, handed over by this page itself
        "font-src 'self'",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
        "object-src 'none'",
    )
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-DNS-Prefetch-Control": "off",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


REJECTION_LOG_INTERVAL = 60.0


class RejectionLog:
    """Security events for refused requests (review G3), aggregated so that a flood cannot rotate away history.

    At most one event per status and interval. `count` includes the refusals suppressed since the previous
    event; refusals after the last event of a burst are only reported with the next one.
    """

    def __init__(self, interval: float = REJECTION_LOG_INTERVAL, clock: Callable[[], float] = time.monotonic) -> None:
        self._interval = interval
        self._clock = clock
        self._lock = threading.Lock()
        self._last: dict[int, float] = {}
        self._pending: dict[int, int] = {}

    def record(self, status: int, request_id: str) -> None:
        with self._lock:
            now = self._clock()
            self._pending[status] = self._pending.get(status, 0) + 1
            if status in self._last and now - self._last[status] < self._interval:
                return
            self._last[status] = now
            count = self._pending.pop(status)
        log_event(logger, "request_rejected", logging.WARNING, status=status, count=count, request_id=request_id)

    def clear(self) -> None:
        with self._lock:
            self._last.clear()
            self._pending.clear()


REJECTIONS = RejectionLog()


class LoopbackGuardMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        request_id = assign_request_id(request)
        # Never accept a client-supplied value for the internal flag.
        request.META[AUTHENTICATED_KEY] = False
        try:
            rejection = self._rejection(request)
            if rejection:
                REJECTIONS.record(rejection, request_id)
            response = error_response(request, rejection) if rejection else self.get_response(request)
        except Exception:
            # Fail closed, and keep the error shape and security headers on this path too.
            log_event(logger, "boundary_error", logging.ERROR, exc_info=True, request_id=request_id)
            response = error_response(request, 500)
        for header, value in SECURITY_HEADERS.items():
            response[header] = value
        response["X-Request-ID"] = request_id
        return response

    def _rejection(self, request: HttpRequest) -> int | None:
        session = runtime.current()
        if session is None:
            return 503
        if request.META.get("HTTP_HOST") != session.authority:
            return 400
        method = request.method or ""
        if method not in ALLOWED_METHODS:
            # Includes OPTIONS: no CORS preflight is ever approved.
            return 405
        origin = request.META.get("HTTP_ORIGIN")
        if origin is not None and origin != session.origin:
            return 403
        if origin is None and method not in SAFE_METHODS:
            return 403
        length = request.META.get("CONTENT_LENGTH") or "0"
        if not (length.isascii() and length.isdigit()):
            return 400
        if int(length) > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            return 413
        if request.path_info == LAUNCH_PATH:
            # The one-time code exchange: it authenticates nobody, it only hands out the cookie (see core.views.launch).
            return None if method == "GET" else 405
        if method in SAFE_METHODS and ui_assets.lookup(request.path_info) is not None:
            return None
        authorization = request.META.get("HTTP_AUTHORIZATION", "")
        if request.path_info == METRICS_PATH and settings.IOAI_METRICS_EXPOSITION:
            scrape = runtime.scrape_credential()
            return None if scrape is not None and scrape.matches(authorization) else 401
        if not session.matches(authorization) and not self._cookie_session(request):
            return 401
        request.META[AUTHENTICATED_KEY] = True
        return None

    @staticmethod
    def _cookie_session(request: HttpRequest) -> bool:
        if request.META.get(CSRF_META) != "1":
            return False
        cookie = request.COOKIES.get(runtime.COOKIE_NAME, "")
        return bool(cookie) and runtime.cookie_session_valid(cookie, request.META.get("HTTP_USER_AGENT", ""))
