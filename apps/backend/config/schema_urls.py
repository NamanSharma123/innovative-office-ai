"""Build the shared OpenAPI contract identically on each host.

Native preview commands have separate platform-specific serializers and native
tests. The desktop launcher continues to use config.urls without filtering.
"""
from config.urls import urlpatterns as desktop_patterns

_MAC_ONLY = {"mac-live", "mac-templates", "mac-workspace"}
urlpatterns = [route for route in desktop_patterns if route.name not in _MAC_ONLY]
