"""Every route, including ones added later, refuses a caller without the launch token (TEST-SEC-60)."""

import re

from django.test import Client

from config.urls import urlpatterns
from core import runtime

# The UI shell is deliberately public: static files from an in-memory allow-list (core.ui_assets).
PUBLIC = {"ui-index", "ui-app", "ui-app-slash", "ui-asset"}


def test_every_api_route_refuses_unauthenticated_foreign_and_wrong_token_callers(session: runtime.Session) -> None:
    """TEST-SEC-60"""
    routes = [pattern for pattern in urlpatterns if getattr(pattern, "name", None) not in PUBLIC]
    assert len(routes) >= 15
    client = Client()
    for pattern in routes:
        path = "/" + re.sub(r"<[^>]+>", "x", str(pattern.pattern))  # type: ignore[union-attr]
        for method in (client.get, client.post):
            anonymous = method(path, HTTP_HOST=session.authority)
            wrong = method(path, HTTP_HOST=session.authority, HTTP_AUTHORIZATION=f"Bearer {runtime.new_token()}")
            foreign = method(path, HTTP_HOST="evil.example", HTTP_AUTHORIZATION=f"Bearer {session.token}")
            # 403: refused by the origin check before the token is looked at.
            assert anonymous.status_code in (401, 403), (path, anonymous.status_code)
            assert wrong.status_code in (401, 403), (path, wrong.status_code)
            assert 400 <= foreign.status_code < 500, (path, foreign.status_code)
