"""The boundary over a real Waitress socket, where header handling is not simulated."""

import http.client
import json
import threading
from collections.abc import Iterator

import pytest
from django.core.wsgi import get_wsgi_application
from waitress import wasyncore
from waitress.server import create_server

from core import runtime


@pytest.fixture
def live() -> Iterator[runtime.Session]:
    server = create_server(get_wsgi_application(), host="127.0.0.1", port=0, threads=2)
    session = runtime.Session(port=int(server.effective_port), token=runtime.new_token())  # type: ignore[union-attr]
    runtime.configure(session)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        yield session
    finally:
        # As the application does: the loop closes its own sockets. From here it could close one it is waiting on.
        server.trigger.pull_trigger(lambda: wasyncore.close_all(server._map))
        thread.join(timeout=10)
        runtime.configure(None)


def request(session: runtime.Session, headers: dict[str, str], host: str | None = None) -> tuple[int, dict[str, str]]:
    connection = http.client.HTTPConnection("127.0.0.1", session.port, timeout=10)
    try:
        connection.putrequest("GET", "/api/v1/health/", skip_host=True)
        connection.putheader("Host", host or session.authority)
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders()
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def test_real_socket_boundary(live: runtime.Session) -> None:
    """TEST-API-01, TEST-SEC-01, TEST-SEC-02, TEST-SEC-03"""
    good = {"Authorization": f"Bearer {live.token}"}
    assert request(live, good)[0] == 200
    assert request(live, {})[0] == 401
    assert request(live, good, host="attacker.example")[0] == 400
    assert request(live, {**good, "Origin": "http://attacker.example"})[0] == 403
    # A header that tries to set the internal WSGI flag must not authenticate.
    assert request(live, {"Ioai.authenticated": "True"})[0] == 401
