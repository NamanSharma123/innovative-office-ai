"""Editor protection: what the check found, checking again, and the setup that needs administrator consent."""

from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core.errors import error_response, reason_response
from engine.netguard import DISPLAY_GROUP
from engine.pdf_views import validated
from engine.protection_setup import ACTIONS, ProtectionSetup
from jobs import views as job_views
from jobs.manager import QueueFull

_setup: ProtectionSetup | None = None


def set_protection_setup(setup: ProtectionSetup | None) -> None:
    global _setup
    _setup = setup


class ProtectionSerializer(serializers.Serializer[Any]):
    network_protection = serializers.ChoiceField(
        choices=["protected", "missing", "ineffective", "unknown", "unsupported"]
    )
    problems = serializers.ListField(child=serializers.CharField())
    programs = serializers.IntegerField()
    rule_group = serializers.CharField()
    setup_available = serializers.BooleanField()


class ProtectionSetupSerializer(serializers.Serializer[Any]):
    action = serializers.ChoiceField(choices=sorted(ACTIONS))
    confirm = serializers.BooleanField()


class ProtectionJobSerializer(serializers.Serializer[Any]):
    job_id = serializers.CharField()


def _answer(setup: ProtectionSetup, refresh: bool) -> Response:
    found = setup.guard.status(refresh=refresh)
    return Response({
        "network_protection": found.state, "problems": list(found.problems), "programs": setup.program_count(),
        "rule_group": DISPLAY_GROUP, "setup_available": setup.available(),
    })


class ProtectionView(GenericAPIView[Any]):
    """The last answer of the read-only firewall check (at most 30 seconds old)."""

    serializer_class = ProtectionSerializer

    def get(self, request: Request) -> Any:
        if _setup is None:
            return error_response(request._request, 503)
        return _answer(_setup, refresh=False)


class ProtectionCheckView(GenericAPIView[Any]):
    """Reads the firewall again now. Changes nothing."""

    serializer_class = ProtectionSerializer

    def post(self, request: Request) -> Any:
        if _setup is None:
            return error_response(request._request, 503)
        return _answer(_setup, refresh=True)


class ProtectionSetupView(GenericAPIView[Any]):
    """Installs or removes the product's rules, as a job. Windows asks for administrator consent."""

    serializer_class = ProtectionJobSerializer

    def post(self, request: Request) -> Any:
        data = validated(ProtectionSetupSerializer, request)
        if data is None or data["confirm"] is not True:
            return error_response(request._request, 400)
        manager = job_views.current_manager()
        if _setup is None or manager is None:
            return error_response(request._request, 503)
        if not _setup.available():
            return reason_response(request._request, 409, "protection_unavailable")
        try:
            job = _setup.submit(manager, data["action"])
        except QueueFull:
            return error_response(request._request, 429)
        return Response({"job_id": job.pk}, status=202)
