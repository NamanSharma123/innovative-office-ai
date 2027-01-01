"""Build-time OpenAPI generation only (drf-spectacular is a development dependency)."""

from config.settings.base import *  # noqa: F403
from config.settings.base import INSTALLED_APPS, REST_FRAMEWORK
from core import __version__

INSTALLED_APPS = [*INSTALLED_APPS, "drf_spectacular"]
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema"}
SPECTACULAR_SETTINGS = {
    "TITLE": "Innovative Office AI local API",
    "VERSION": __version__,
    "DESCRIPTION": "Authenticated loopback API. Errors use the Error schema.",
    "SECURITY": [{"launchToken": []}],
    # Three requests of the Mac editor share this list of choices.
    "ENUM_NAME_OVERRIDES": {"KindEnum": ["writer", "sheets", "slides"]},
    "APPEND_COMPONENTS": {
        "securitySchemes": {"launchToken": {"type": "http", "scheme": "bearer"}},
        "schemas": {
            "Error": {
                "type": "object",
                "properties": {name: {"type": "string"} for name in ("code", "message", "request_id")},
                "required": ["code", "message", "request_id"],
            }
        },
    },
}

# Shared public API only. Platform preview routes are tested with their host.
ROOT_URLCONF = "config.schema_urls"
