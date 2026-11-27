"""Foundation endpoints."""

from pathlib import Path
from typing import Any

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import __version__, metrics, resources
from core.logging_config import BoundedFileHandler

API_VERSION = "v1"


class HealthSerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=["ok"])
    version = serializers.CharField()
    api_version = serializers.CharField()


class HealthView(GenericAPIView[Any]):
    """Reports that the local backend is serving, with application and API versions."""

    serializer_class = HealthSerializer

    def get(self, request: Request) -> Response:
        payload = {"status": "ok", "version": __version__, "api_version": API_VERSION}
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
