"""Settings shared by every profile. Secure by default."""

import secrets

DEBUG = False
# Per-process value: nothing persistent is signed with it.
SECRET_KEY = secrets.token_urlsafe(64)
ALLOWED_HOSTS: list[str] = ["127.0.0.1"]

INSTALLED_APPS: list[str] = ["rest_framework"]
MIDDLEWARE: list[str] = []
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# Persistence arrives with job and recent-file state (P1-09).
DATABASES: dict[str, dict[str, str]] = {}

USE_TZ = True
USE_I18N = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en"
