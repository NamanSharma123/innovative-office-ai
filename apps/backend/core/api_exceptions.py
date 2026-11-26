"""DRF exception handler, kept apart from core.errors to avoid an import cycle with rest_framework.views."""

from typing import Any

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from core.errors import error_body
from core.request_context import request_id_of


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    """Replace DRF details, which can echo input, with the fixed shape. Unknown errors become a 500."""
    response = drf_exception_handler(exc, context)
    if response is None:
        return None
    underlying = getattr(context.get("request"), "_request", None)
    response.data = error_body(response.status_code, request_id_of(underlying))
    return response
