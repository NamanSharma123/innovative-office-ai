"""WSGI entry point; the profile defaults to the secure desktop settings."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
application = get_wsgi_application()
