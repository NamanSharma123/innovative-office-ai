"""Foundation endpoints."""

from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core import __version__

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
