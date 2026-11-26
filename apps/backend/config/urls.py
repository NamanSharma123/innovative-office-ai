"""Root URL configuration. API routes are added under /api/v1/ as they are implemented."""

from django.urls import URLPattern, URLResolver

urlpatterns: list[URLPattern | URLResolver] = []
