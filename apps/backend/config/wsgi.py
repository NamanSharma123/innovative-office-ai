"""WSGI entry point. The product profile is forced: an inherited variable cannot select another one."""

import os

from django.core.wsgi import get_wsgi_application

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
application = get_wsgi_application()
