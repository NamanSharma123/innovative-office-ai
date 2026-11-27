"""Settings shared by every profile. Secure by default."""

import secrets
import tempfile

DEBUG = False
# Per-process value: nothing persistent is signed with it.
SECRET_KEY = secrets.token_urlsafe(64)
ALLOWED_HOSTS: list[str] = ["127.0.0.1"]
USE_X_FORWARDED_HOST = False

INSTALLED_APPS: list[str] = ["rest_framework", "jobs"]
# Performance is outermost so that rejected requests are measured too.
MIDDLEWARE: list[str] = [
    "core.performance_middleware.PerformanceMiddleware",
    "core.security_middleware.LoopbackGuardMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# JSON control requests only; documents are never uploaded through the API.
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 200
DATA_UPLOAD_MAX_NUMBER_FILES = 0

REST_FRAMEWORK: dict[str, object] = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["core.permissions.HasLaunchSession"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "core.api_exceptions.api_exception_handler",
    "UNAUTHENTICATED_USER": None,
}

# Django's default logging is disabled; core.logging_config writes redacted local files (launcher).
LOGGING_CONFIG = None

# Volume measured by diagnostics; the launcher sets the real application data directory.
IOAI_DATA_DIR = tempfile.gettempdir()
IOAI_METRICS_EXPOSITION = False

# The launcher sets NAME to a file in a private folder (jobs.database). While it is empty, every use fails.
DATABASES: dict[str, dict[str, object]] = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": "",
        "OPTIONS": {
            "timeout": 5,
            # Take the write lock at the start of a transaction, so waiting happens in busy_timeout.
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;",
        },
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

USE_TZ = True
USE_I18N = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en"
