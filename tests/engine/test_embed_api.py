"""TEST-EMB-30..: the API of the document edited inside the window (ADR 0009), through the real local server.

Negative tests for the page's trust boundary: only rectangles, allowlisted command names and booleans get through,
nothing carries a path, handle or process id, and a start is refused before the network protection is verified.
No LibreOffice window is opened here (the real flow is TEST-EMB-20)."""

import json
from typing import Any

import pytest
from test_documents_api import App, app  # noqa: F401

from engine import views
from engine.detect import Engine
from engine.embed import views as embed_views
from engine.netguard import NetworkProtection

REGION = {"x": 10, "y": 20, "width": 800, "height": 600, "viewport_width": 1100}


@pytest.fixture(autouse=True)
def fresh_manager() -> Any:
    embed_views.reset_manager()
    yield
    embed_views.reset_manager()


def test_start_refuses_bad_bodies_before_anything_starts(app: App) -> None:  # noqa: F811
    """TEST-EMB-30"""
    bad_regions = [
        {**REGION, "width": -1}, {**REGION, "x": 10**9}, {**REGION, "viewport_width": 5}, {**REGION, "extra": 1},
        {key: value for key, value in REGION.items() if key != "y"}, {**REGION, "x": "ten"}, {**REGION, "x": None},
    ]
    for region in bad_regions:
        status, _ = app.call("POST", "/api/v1/editor/documents/", {"type": "writer", "region": region})
        assert status == 400, region
    for body in (
        {"type": "macro", "region": REGION}, {"region": REGION}, {"type": "writer"},
        {"type": "writer", "region": REGION, "path": "C:\\x"}, {"type": "writer", "region": REGION, "pid": 4}, [],
    ):
        status, _ = app.call("POST", "/api/v1/editor/documents/", body)  # type: ignore[arg-type]
        assert status == 400, body
    # NaN is accepted by the JSON parser and by a bare number check: the region itself must refuse it.
    connection_body = json.dumps({"type": "writer", "region": {**REGION, "x": float("nan")}})
    assert "NaN" in connection_body
    status, _ = app.call("POST", "/api/v1/editor/documents/", json.loads(connection_body))
    assert status == 400
    assert app.call("GET", "/api/v1/editor/status/")[1]["state"] == "none"


def test_start_is_refused_while_the_network_protection_is_not_verified(app: App) -> None:  # noqa: F811
    """TEST-EMB-31: the same rule as every editor start."""
    assert views._service is not None
    # Make this gate reachable even on a machine where detection found no engine.
    views._service.engine = Engine("available", program=app.work)
    views._service.network_protection = lambda: NetworkProtection("missing")  # type: ignore[method-assign]
    status, body = app.call("POST", "/api/v1/editor/documents/", {"type": "writer", "region": REGION})
    assert status == 503 and body["reason"] == "network_protection_missing"
    assert app.call("GET", "/api/v1/editor/status/")[1]["state"] == "none"


def test_commands_and_overlay_and_close_are_narrow(app: App) -> None:  # noqa: F811
    """TEST-EMB-32"""
    for name in (".uno:Quit", "bold; calc", "../x", "", "dispatch", "shutdown", "store_as"):
        status, _ = app.call("POST", "/api/v1/editor/command/", {"name": name, "arguments": {}})
        assert status == 400, name
    assert app.call("POST", "/api/v1/editor/command/", {"name": "bold", "arguments": {}, "target": "x"})[0] == 400
    assert app.call("POST", "/api/v1/editor/command/", {"name": "bold"})[0] == 409  # a valid name, but no document
    assert app.call("POST", "/api/v1/editor/overlay/", {"open": "maybe"})[0] == 400
    assert app.call("POST", "/api/v1/editor/overlay/", {"open": True, "x": 1})[0] == 400
    assert app.call("POST", "/api/v1/editor/overlay/", {"open": True})[0] == 200
    assert app.call("POST", "/api/v1/editor/region/", {**REGION, "height": -5})[0] == 400
    assert app.call("POST", "/api/v1/editor/region/", REGION)[0] == 200
    assert app.call("POST", "/api/v1/editor/close/", {"discard": "yes please"})[0] == 400
    assert app.call("POST", "/api/v1/editor/close/", {"discard": True})[0] == 200


def test_save_and_export_need_a_document(app: App) -> None:  # noqa: F811
    """TEST-EMB-33: a path in the body is refused; with no document there is nothing to save."""
    assert app.call("POST", "/api/v1/editor/save/", {"path": "C:\\Synthetic\\a.docx"})[0] == 400
    status, body = app.call("POST", "/api/v1/editor/save/", {})
    assert status == 409 and body["reason"] == "no_document"
    status, body = app.call("POST", "/api/v1/editor/export-pdf/", {})
    assert status == 409 and body["reason"] == "no_document"
    assert set(app.call("GET", "/api/v1/editor/status/")[1]) == {
        "state", "reason", "kind", "timings", "title", "modified", "active", "documents",
    }


def test_a_memory_refusal_is_a_controlled_client_response_not_a_server_error(
    app: App, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    """TEST-EMB-75: 'close a document first' is 409 with a fixed reason (not logged as a server fault); other
    refusals keep their own statuses."""
    from unittest.mock import Mock

    from engine.embed.manager import EditorRefused

    assert views._service is not None
    views._service.engine = Engine("available", program=app.work)
    views._service.network_protection = lambda: NetworkProtection("verified")  # type: ignore[method-assign]
    manager = Mock()
    monkeypatch.setattr(embed_views, "current_manager", lambda: manager)
    for code, expected in (("not_enough_memory", 409), ("too_many_documents", 503), ("opening_disabled", 403)):
        manager.start.side_effect = EditorRefused(code)
        status, body = app.call("POST", "/api/v1/editor/documents/", {"type": "writer", "region": REGION})
        assert (status, body["reason"]) == (expected, code), code
