"""Second, independent deny-by-default layer for every DRF view."""

from typing import TYPE_CHECKING

from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from core.security_middleware import AUTHENTICATED_KEY

if TYPE_CHECKING:
    # DRF imports this module while rest_framework.views is still initializing.
    from rest_framework.views import APIView


class HasLaunchSession(BasePermission):
    def has_permission(self, request: Request, view: APIView) -> bool:
        return request.META.get(AUTHENTICATED_KEY) is True
