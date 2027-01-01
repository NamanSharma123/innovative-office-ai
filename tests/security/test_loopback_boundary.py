"""Abuse cases for the loopback boundary."""

from typing import Any

import pytest
from django.test import Client, override_settings
from django.urls import path
from rest_framework.response import Response
from rest_framework.views import APIView

from core import runtime
from core.permissions import HasLaunchSession

URL = "/api/v1/health/"


def call(session: runtime.Session | None, method: str = "get", url: str = URL, **headers: Any) -> Any:
    defaults: dict[str, str] = {}
    if session is not None:
        defaults = {"HTTP_HOST": session.authority, "HTTP_AUTHORIZATION": f"Bearer {session.token}"}
    merged = {key: value for key, value in {**defaults, **headers}.items() if value is not None}
    return getattr(Client(raise_request_exception=False), method)(url, **merged)


def assert_error(response: Any, status: int, code: str) -> None:
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"code", "message", "request_id"}
    assert body["code"] == code
    assert body["request_id"] == response["X-Request-ID"]


def test_unconfigured_server_refuses_everything() -> None:
    """TEST-SEC-01: fail closed."""
    assert_error(call(None, HTTP_HOST="127.0.0.1:50123"), 503, "unavailable")


@pytest.mark.parametrize("value", [None, "", "Bearer", "Bearer ", "Bearer wrong", "Basic abc", "bearer x", "Bearer é"])
def test_missing_or_wrong_token_is_rejected(session: runtime.Session, value: str | None) -> None:
    """TEST-SEC-01"""
    assert_error(call(session, HTTP_AUTHORIZATION=value), 401, "unauthorized")


def test_near_miss_tokens_are_rejected(session: runtime.Session) -> None:
    """TEST-SEC-01"""
    for supplied in (session.token[:-1], session.token + "A", session.token.swapcase()):
        assert call(session, HTTP_AUTHORIZATION=f"Bearer {supplied}").status_code == 401


def test_token_in_query_string_or_cookie_does_not_authenticate(session: runtime.Session) -> None:
    """TEST-SEC-01"""
    response = call(session, url=f"{URL}?token={session.token}", HTTP_AUTHORIZATION=None,
                    HTTP_COOKIE=f"token={session.token}")
    assert response.status_code == 401


@pytest.mark.parametrize("url", ["/api", "/api/", "/api/v1/unknown/", "/api/v1/health"])
def test_all_api_paths_require_authentication(session: runtime.Session, url: str) -> None:
    """TEST-SEC-01: unknown routes do not reveal themselves without a token."""
    assert call(session, url=url, HTTP_AUTHORIZATION=None).status_code == 401


@pytest.mark.parametrize("host", [None, "evil.example", "localhost:50123", "127.0.0.1", "127.0.0.1:50124",
                                  "127.0.0.1:50123.evil.example", "[::1]:50123", "127.0.0.1:50123@evil.example"])
def test_unexpected_host_is_rejected(session: runtime.Session, host: str | None) -> None:
    """TEST-SEC-02: DNS rebinding."""
    assert_error(call(session, HTTP_HOST=host), 400, "bad_request")


def test_forwarded_host_is_ignored(session: runtime.Session) -> None:
    """TEST-SEC-02"""
    response = call(session, HTTP_HOST="evil.example", HTTP_X_FORWARDED_HOST=session.authority)
    assert response.status_code == 400


@pytest.mark.parametrize("origin", ["null", "https://evil.example", "http://localhost:50123",
                                    "https://127.0.0.1:50123", "http://127.0.0.1:50124", ""])
def test_foreign_origin_is_rejected(session: runtime.Session, origin: str) -> None:
    """TEST-SEC-03"""
    assert_error(call(session, HTTP_ORIGIN=origin), 403, "forbidden")


def test_unsafe_method_requires_exact_origin(session: runtime.Session) -> None:
    """TEST-SEC-03"""
    assert call(session, "post").status_code == 403
    # With the right origin the request passes the boundary and reaches the view, which has no POST.
    assert call(session, "post", HTTP_ORIGIN=session.origin).status_code == 405


@pytest.mark.parametrize("method", ["options", "put", "patch", "delete", "trace"])
def test_other_methods_and_preflight_are_rejected(session: runtime.Session, method: str) -> None:
    """TEST-SEC-03"""
    response = call(session, method, HTTP_ORIGIN=session.origin)
    assert response.status_code == 405
    assert not any(header.lower().startswith("access-control-") for header in response.headers)


def test_security_headers_and_no_cookies(session: runtime.Session) -> None:
    """TEST-SEC-05 and TEST-SEC-03"""
    for response in (call(session, HTTP_ORIGIN=session.origin), call(session, HTTP_AUTHORIZATION=None)):
        policy = response["Content-Security-Policy"]
        assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
        assert "unsafe-" not in policy and "*" not in policy and "http" not in policy
        assert response["X-Content-Type-Options"] == "nosniff"
        assert response["X-Frame-Options"] == "DENY"
        assert response["Referrer-Policy"] == "no-referrer"
        assert response["Cache-Control"] == "no-store"
        assert response["X-DNS-Prefetch-Control"] == "off"
        assert not response.cookies
        assert not any(header.lower().startswith("access-control-") for header in response.headers)


@pytest.mark.parametrize(("length", "status"), [("1048577", 413), ("-1", 400), ("abc", 400), ("1e3", 400),
                                                ("１０", 400)])
def test_body_length_limits(session: runtime.Session, length: str, status: int) -> None:
    """TEST-SEC-20"""
    from django.test import RequestFactory

    from core.security_middleware import LoopbackGuardMiddleware

    request = RequestFactory().get(URL, HTTP_HOST=session.authority)
    request.META["CONTENT_LENGTH"] = length
    response = LoopbackGuardMiddleware(lambda _: pytest.fail("must not reach the view"))(request)
    assert response.status_code == status


def test_token_never_appears_in_responses_or_repr(session: runtime.Session) -> None:
    """TEST-SEC-14"""
    assert session.token not in repr(session)
    for response in (call(session), call(session, url="/api/v1/unknown/")):
        assert session.token.encode() not in response.content


class DeniedByDefault(APIView):
    def get(self, request: Any) -> Response:
        return Response({"reached": True})


class Exploding(APIView):
    def get(self, request: Any) -> Response:
        raise RuntimeError(r"secret path C:\Users\someone\private.docx")


urlpatterns = [path("outside-api/", DeniedByDefault.as_view()), path("api/v1/explode/", Exploding.as_view())]
handler500 = "core.errors.server_error"


@override_settings(ROOT_URLCONF=__name__)
def test_every_path_requires_a_token_even_outside_the_api_prefix(session: runtime.Session) -> None:
    """TEST-SEC-01: deny by default; no prefix is public."""
    for url in ("/outside-api/", "//api/v1/health/", "/API/v1/health/", "/%2Fapi/v1/health/", "/", "/metrics"):
        assert call(session, url=url, HTTP_AUTHORIZATION=None).status_code == 401, url
    forged = call(session, url="/outside-api/", HTTP_AUTHORIZATION=None, **{"ioai.authenticated": True})
    assert forged.status_code == 401


def test_view_permission_is_an_independent_layer() -> None:
    """TEST-SEC-01: DRF denies unless the guard marked the request."""
    from django.test import RequestFactory

    from core.security_middleware import AUTHENTICATED_KEY

    assert HasLaunchSession in DeniedByDefault().permission_classes
    request = RequestFactory().get("/")
    for value in (None, False, "True", 1):
        request.META[AUTHENTICATED_KEY] = value
        assert HasLaunchSession().has_permission(request, DeniedByDefault()) is False  # type: ignore[arg-type]
    request.META[AUTHENTICATED_KEY] = True
    assert HasLaunchSession().has_permission(request, DeniedByDefault()) is True  # type: ignore[arg-type]


def test_boundary_failure_is_closed_and_keeps_headers(session: runtime.Session) -> None:
    """TEST-SEC-14"""
    from django.test import RequestFactory

    from core.security_middleware import LoopbackGuardMiddleware

    def explode(_: Any) -> Any:
        raise RuntimeError("private detail")

    request = RequestFactory().get(URL, HTTP_HOST=session.authority, HTTP_AUTHORIZATION=f"Bearer {session.token}")
    response = LoopbackGuardMiddleware(explode)(request)
    assert response.status_code == 500 and b"private" not in response.content
    assert "default-src 'none'" in response["Content-Security-Policy"]


@override_settings(ROOT_URLCONF=__name__)
def test_unhandled_errors_do_not_leak_details(session: runtime.Session) -> None:
    """TEST-SEC-14"""
    response = call(session, url="/api/v1/explode/")
    assert_error(response, 500, "internal_error")
    assert b"private" not in response.content and b"Traceback" not in response.content


@pytest.mark.parametrize(("port", "token"), [(0, "a" * 43), (70000, "a" * 43), (1000, "short")])
def test_weak_sessions_cannot_be_constructed(port: int, token: str) -> None:
    """TEST-SEC-01"""
    with pytest.raises(ValueError):
        runtime.Session(port=port, token=token)


def test_tokens_are_long_and_unique() -> None:
    """TEST-SEC-01"""
    tokens = {runtime.new_token() for _ in range(100)}
    assert len(tokens) == 100 and all(len(token) >= 43 for token in tokens)
