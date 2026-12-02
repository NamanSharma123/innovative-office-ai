"""The only error shape the API returns: {code, message, request_id}. Messages are fixed, safe text."""

from django.http import HttpRequest, JsonResponse

from core.request_context import request_id_of

MESSAGES: dict[int, tuple[str, str]] = {
    400: ("bad_request", "The request is invalid."),
    401: ("unauthorized", "Authentication is required."),
    403: ("forbidden", "The request is not allowed."),
    404: ("not_found", "The resource was not found."),
    405: ("method_not_allowed", "The method is not allowed."),
    406: ("not_acceptable", "The requested response format is not available."),
    409: ("conflict", "The request conflicts with an earlier request."),
    413: ("payload_too_large", "The request body is too large."),
    415: ("unsupported_media_type", "The content type is not supported."),
    422: ("document_rejected", "The document cannot be opened safely."),
    429: ("too_many_requests", "Too many requests. Try again shortly."),
    500: ("internal_error", "An internal error occurred."),
    503: ("unavailable", "The service is temporarily unavailable."),
}


def rejection_response(request: HttpRequest | None, reasons: list[str]) -> JsonResponse:
    """422 with fixed, plain-language reasons. Never document text, names or paths."""
    body: dict[str, object] = dict(error_body(422, request_id_of(request)))
    body["reasons"] = reasons
    return JsonResponse(body, status=422)


def reason_response(request: HttpRequest | None, status: int, reason: str) -> JsonResponse:
    """The standard error body plus a fixed reason code (never a path, name or document text)."""
    body: dict[str, object] = dict(error_body(status, request_id_of(request)))
    body["reason"] = reason
    return JsonResponse(body, status=status)


def error_body(status: int, request_id: str) -> dict[str, str]:
    code, message = MESSAGES.get(status, ("error", "The request failed."))
    return {"code": code, "message": message, "request_id": request_id}


def error_response(request: HttpRequest | None, status: int) -> JsonResponse:
    return JsonResponse(error_body(status, request_id_of(request)), status=status)


def bad_request(request: HttpRequest, exception: Exception) -> JsonResponse:
    return error_response(request, 400)


def permission_denied(request: HttpRequest, exception: Exception) -> JsonResponse:
    return error_response(request, 403)


def not_found(request: HttpRequest, exception: Exception) -> JsonResponse:
    return error_response(request, 404)


def server_error(request: HttpRequest) -> JsonResponse:
    return error_response(request, 500)
