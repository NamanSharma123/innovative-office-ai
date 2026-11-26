"""Root URL configuration. API routes are added under /api/v1/ as they are implemented."""

from django.urls import path

from core.views import HealthView

urlpatterns = [path("api/v1/health/", HealthView.as_view(), name="health")]

handler400 = "core.errors.bad_request"
handler403 = "core.errors.permission_denied"
handler404 = "core.errors.not_found"
handler500 = "core.errors.server_error"
