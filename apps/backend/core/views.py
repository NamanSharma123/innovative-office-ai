"""Foundation endpoints."""

from pathlib import Path
from typing import Any

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import __version__, build_info, metrics, resources, runtime
from core.errors import error_response
from core.logging_config import BoundedFileHandler

API_VERSION = "v1"


class HealthSerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=["ok"])
    version = serializers.CharField()
    api_version = serializers.CharField()
    build = serializers.CharField()


class HealthView(GenericAPIView[Any]):
    """Reports that the local backend is serving, with application and API versions."""

    serializer_class = HealthSerializer

    def get(self, request: Request) -> Response:
        payload = {
            "status": "ok", "version": __version__, "api_version": API_VERSION, "build": build_info.read()["label"],
        }
        return Response(self.get_serializer(payload).data)


class LatencySerializer(serializers.Serializer[Any]):
    route = serializers.CharField()
    method = serializers.CharField()
    count = serializers.IntegerField()
    p50_ms = serializers.FloatField()
    p95_ms = serializers.FloatField()
    p99_ms = serializers.FloatField()


class SystemResourcesSerializer(serializers.Serializer[Any]):
    backend_rss_bytes = serializers.IntegerField(allow_null=True)
    children_rss_bytes = serializers.IntegerField(allow_null=True)
    child_processes = serializers.IntegerField(allow_null=True)
    cpu_utilization_ratio = serializers.FloatField(allow_null=True)
    disk_free_bytes = serializers.IntegerField(allow_null=True)
    dropped_log_records = serializers.IntegerField()
    latency = LatencySerializer(many=True)


class SystemResourcesView(GenericAPIView[Any]):
    """Local diagnostics: process resources and recent server latency percentiles."""

    serializer_class = SystemResourcesSerializer

    def get(self, request: Request) -> Response:
        payload = {
            **resources.snapshot(Path(settings.IOAI_DATA_DIR)),
            "dropped_log_records": BoundedFileHandler.dropped,
            "latency": metrics.LATENCY.summary(),
        }
        return Response(self.get_serializer(payload).data)


def metrics_exposition(request: HttpRequest) -> HttpResponse:
    """Engineering profile only; the loopback guard requires the separate scrape credential."""
    resources.snapshot(Path(settings.IOAI_DATA_DIR))
    return HttpResponse(metrics.exposition(), content_type="text/plain; version=0.0.4; charset=utf-8")


def launch(request: HttpRequest) -> HttpResponse:
    """The one-time exchange of a bootstrap code for the cookie session (ADR 0010 D1).

    Reached only through the loopback guard (Host, method and size already checked). A wrong, expired or used code gets
    the same fixed 401. On success the code is gone from the address (303 to the UI) and the cookie is HttpOnly and
    SameSite=Strict. The code is never logged or echoed.
    """
    code = request.GET.get("code", "")
    if not (0 < len(code) <= 128) or len(request.GET) != 1:
        return error_response(request, 401)
    cookie = runtime.redeem_bootstrap_code(code, request.META.get("HTTP_USER_AGENT", ""))
    if cookie is None:
        return error_response(request, 401)
    response = HttpResponse(status=303)
    response["Location"] = "/"
    response.set_cookie(runtime.COOKIE_NAME, cookie, httponly=True, samesite="Strict", path="/")
    return response
