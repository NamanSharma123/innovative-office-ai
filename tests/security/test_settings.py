"""Product settings must stay hardened."""

import importlib


def test_desktop_profile_is_hardened() -> None:
    """TEST-SEC-14"""
    desktop = importlib.import_module("config.settings.desktop")
    assert desktop.DEBUG is False
    assert desktop.ALLOWED_HOSTS == ["127.0.0.1"]
    assert len(desktop.SECRET_KEY) >= 50
    assert not any("cors" in name.lower() for name in [*desktop.INSTALLED_APPS, *desktop.MIDDLEWARE])
