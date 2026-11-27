"""Outermost middleware: server wall time, database time, payload size and safe slow/failure events."""

import logging
import time
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

from core import metrics
from core.db_timing import track_queries
from core.logging_config import log_event
from core.request_context import META_KEY
from core.security_middleware import AUTHENTICATED_KEY

logger = logging.getLogger("ioai.http")
SLOW_SECONDS = 0.1


class PerformanceMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        started = time.perf_counter_ns()
        with track_queries() as queries:
            response = self.get_response(request)
        seconds = (time.perf_counter_ns() - started) / 1e9
        match = request.resolver_match
        # The route template, never the requested path.
        route = (match.route or "/") if match else metrics.UNMATCHED
        method = request.method if request.method in metrics.METHODS else "OTHER"
        size = 0 if response.streaming else len(response.content)
        metrics.record_request(route, method, response.status_code, seconds, size)
        if request.META.get(AUTHENTICATED_KEY) is True:
            response["Server-Timing"] = f"app;dur={seconds * 1000:.2f}, db;dur={queries.seconds * 1000:.2f}"
        if response.status_code >= 500 or seconds > SLOW_SECONDS:
            log_event(
                logger, "request_failed" if response.status_code >= 500 else "request_slow", logging.WARNING,
                request_id=request.META.get(META_KEY), route=route, method=method, status=response.status_code,
                duration_ms=seconds * 1000, db_ms=queries.seconds * 1000, db_queries=queries.count,
                response_bytes=size,
            )
        return response
