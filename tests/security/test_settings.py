"""Product settings must stay hardened."""

import importlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_desktop_profile_is_hardened() -> None:
    """TEST-SEC-14"""
    desktop = importlib.import_module("config.settings.desktop")
    assert desktop.DEBUG is False
    assert desktop.ALLOWED_HOSTS == ["127.0.0.1"]
    assert len(desktop.SECRET_KEY) >= 50
    assert desktop.MIDDLEWARE == [
        "core.performance_middleware.PerformanceMiddleware",
        "core.security_middleware.LoopbackGuardMiddleware",
    ]
    assert desktop.REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] == ["core.permissions.HasLaunchSession"]
    assert desktop.LOGGING_CONFIG is None
    assert desktop.IOAI_METRICS_EXPOSITION is False
    assert desktop.DATA_UPLOAD_MAX_MEMORY_SIZE == 1024 * 1024
    assert not any("cors" in name.lower() for name in [*desktop.INSTALLED_APPS, *desktop.MIDDLEWARE])


def test_wsgi_entry_point_ignores_an_inherited_settings_profile() -> None:
    """TEST-SEC-14: review finding F5."""
    code = "from config.wsgi import application;from django.conf import settings;print(settings.DEBUG)"
    result = subprocess.run(  # noqa: S603 - fixed argument list
        [sys.executable, "-c", code], cwd=ROOT / "apps/backend", capture_output=True, text=True, check=True,
        timeout=60, env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.development"},
    )
    assert result.stdout.strip() == "False"
