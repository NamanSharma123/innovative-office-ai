"""macOS custom-scheme policy and authenticated loopback transport (no PyObjC needed)."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ioai_launcher.macos import (
    APP_BOUND_SCHEME,
    MacWebKitTransport,
    NativeRequestError,
    _prepare_content_view,
    _route,
    is_application_navigation,
)


class NativeWindowTests(unittest.TestCase):
    def test_fit_visible_screen_and_focus(self):
        view = Mock()
        window = view.window()
        frame = SimpleNamespace(origin=SimpleNamespace(x=140, y=-30), size=SimpleNamespace(width=1280, height=820))
        window.frame.return_value = frame
        window.screen().visibleFrame.return_value = SimpleNamespace(
            origin=SimpleNamespace(x=-1024, y=40), size=SimpleNamespace(width=1024, height=700)
        )
        _prepare_content_view(view)
        window.frameRectForContentRect_.assert_called_once_with(((0, 0), (520, 560)))
        window.setMinSize_.assert_called_once_with(window.frameRectForContentRect_.return_value.size)
        self.assertEqual((frame.origin.x, frame.origin.y), (-1024, 40))
        self.assertEqual((frame.size.width, frame.size.height), (1024, 700))
        window.setFrame_display_.assert_called_once_with(frame, True)
        window.makeFirstResponder_.assert_called_once_with(view)

    def test_focus_without_screen(self):
        view = Mock()
        window = view.window()
        window.screen.return_value = None
        _prepare_content_view(view)
        window.setFrame_display_.assert_not_called()
        window.makeFirstResponder_.assert_called_once_with(view)


class NativeBridgeTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "the Mac window")
    def test_a_page_cannot_call_python_through_the_script_bridge(self) -> None:
        from webview.platforms import cocoa

        from ioai_launcher import macos

        message = SimpleNamespace(body=lambda: json.dumps({"funcName": "read", "params": "[]", "id": "1"}))

        def send() -> int:
            window = SimpleNamespace(js_api=None)
            bridge = cocoa.BrowserView.JSBridge.alloc().initWithObject_(window)
            with patch.object(cocoa, "js_bridge_call") as called:
                bridge.userContentController_didReceiveScriptMessage_(None, message)
            return called.call_count

        self.assertEqual(send(), 1)  # control: the library's own bridge passes the call on
        restore = macos._install_cocoa_guards(None)
        try:
            self.assertEqual(send(), 0)
        finally:
            restore()

    def test_the_window_offers_no_python_object_to_the_page(self) -> None:
        source = (Path(__file__).parents[2] / "apps/desktop/ioai_launcher")
        for path in source.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"js_api\s*=\s*(?!None)|\.expose\(", text), path.name)


class NativeSchemePolicyTests(unittest.TestCase):
    def test_custom_scheme_is_listed_in_webkit_app_bound_format(self) -> None:
        self.assertEqual(APP_BOUND_SCHEME, "ioaiapp:")

    def test_allows_only_application_navigation(self) -> None:
        self.assertTrue(is_application_navigation("ioaiapp://app/"))
        self.assertTrue(is_application_navigation("ioaiapp://app/app"))
        self.assertTrue(is_application_navigation("ioaiapp://app/#/settings"))
        self.assertTrue(is_application_navigation("ioaiapp://app/app#/settings"))
        for url in (
            "https://example.com/",
            "ioaiapp://evil/",
            "ioaiapp://app/api/v1/health/",
            "ioaiapp://app/?path=elsewhere",
            "ioaiapp://app/app#/unknown",
            "ioaiapp://user@app/",
        ):
            self.assertFalse(is_application_navigation(url), url)

    def test_routes_only_ui_and_api_resources(self) -> None:
        self.assertEqual(_route("ioaiapp://app/", "GET"), ("/", False))
        self.assertEqual(_route("ioaiapp://app/app", "GET"), ("/app", False))
        self.assertEqual(_route("ioaiapp://app/app#/settings", "GET"), ("/app", False))
        self.assertEqual(_route("ioaiapp://app/#/pdf", "GET"), ("/", False))
        self.assertEqual(_route("ioaiapp://app/assets/app-123.js", "GET"), ("/assets/app-123.js", False))
        self.assertEqual(_route("ioaiapp://app/api/v1/health/", "GET"), ("/api/v1/health/", True))
        for url, method in (
            ("https://example.com/", "GET"),
            ("ioaiapp://attacker/api/v1/health/", "GET"),
            ("ioaiapp://user@app/api/v1/health/", "GET"),
            ("ioaiapp://app:44/api/v1/health/", "GET"),
            ("ioaiapp://app/api/v1/health/?x=1", "GET"),
            ("ioaiapp://app/api/v1/health/#/settings", "GET"),
            ("ioaiapp://app/app#/unknown", "GET"),
            ("ioaiapp://app/api/v1/%2e%2e/health/", "GET"),
            ("ioaiapp://app/assets/a/b.js", "GET"),
            ("ioaiapp://app/unknown/", "GET"),
            ("ioaiapp://app/assets/app.js", "POST"),
            ("ioaiapp://app/api/v1/health/", "OPTIONS"),
        ):
            with self.subTest(url=url, method=method), self.assertRaises(NativeRequestError):
                _route(url, method)


class NativeLoopbackTransportTests(unittest.TestCase):
    def test_api_get_adds_token_natively_and_strips_untrusted_headers(self) -> None:
        calls: list[tuple[str, str, bytes | None, dict[str, str]]] = []

        class Response:
            status = 200

            @staticmethod
            def read(limit: int) -> bytes:
                return b'{"status":"ok"}'

            @staticmethod
            def getheaders() -> list[tuple[str, str]]:
                return [
                    ("Content-Type", "application/json"),
                    ("Set-Cookie", "secret=bad"),
                    ("X-Request-ID", "a" * 32),
                ]

        class Connection:
            @staticmethod
            def request(method: str, path: str, *, body: bytes | None, headers: dict[str, str]) -> None:
                calls.append((method, path, body, headers))

            @staticmethod
            def getresponse() -> Response:
                return Response()

        session = SimpleNamespace(
            port=50123, authority="127.0.0.1:50123", origin="http://127.0.0.1:50123", token="t" * 48
        )
        result = MacWebKitTransport(session).request(
            "ioaiapp://app/api/v1/health/",
            "GET",
            {"Accept": "application/json", "Authorization": "Bearer attacker", "Cookie": "sid=attacker"},
            b"",
            connection=Connection(),
        )
        self.assertEqual(result.status, 200)
        self.assertEqual(result.body, b'{"status":"ok"}')
        self.assertNotIn("Set-Cookie", result.headers)
        self.assertEqual(calls[0][0:3], ("GET", "/api/v1/health/", None))
        self.assertEqual(calls[0][3]["Authorization"], f"Bearer {session.token}")
        self.assertEqual(calls[0][3]["Origin"], session.origin)
        self.assertNotIn("Cookie", calls[0][3])

    def test_static_ui_requests_never_receive_the_launch_token(self) -> None:
        calls: list[dict[str, str]] = []

        class Response:
            status = 200

            @staticmethod
            def read(limit: int) -> bytes:
                return b"<html></html>"

            @staticmethod
            def getheaders() -> list[tuple[str, str]]:
                return [("Content-Type", "text/html; charset=utf-8")]

        class Connection:
            @staticmethod
            def request(method: str, path: str, *, body: bytes | None, headers: dict[str, str]) -> None:
                calls.append(headers)

            @staticmethod
            def getresponse() -> Response:
                return Response()

        session = SimpleNamespace(
            port=50123, authority="127.0.0.1:50123", origin="http://127.0.0.1:50123", token="t" * 48
        )
        result = MacWebKitTransport(session).request(
            "ioaiapp://app/", "GET", {}, b"", connection=Connection()
        )
        self.assertEqual(result.status, 200)
        self.assertNotIn("Authorization", calls[0])
        self.assertNotIn(session.token, str(calls[0]))

    def test_redirects_are_refused(self) -> None:
        class Response:
            status = 302

            @staticmethod
            def read(limit: int) -> bytes:
                return b""

        class Connection:
            @staticmethod
            def request(method: str, path: str, *, body: bytes | None, headers: dict[str, str]) -> None:
                pass

            @staticmethod
            def getresponse() -> Response:
                return Response()

        session = SimpleNamespace(
            port=50123, authority="127.0.0.1:50123", origin="http://127.0.0.1:50123", token="t" * 48
        )
        with self.assertRaisesRegex(NativeRequestError, "redirect_refused"):
            MacWebKitTransport(session).request(
                "ioaiapp://app/api/v1/health/", "GET", {}, b"", connection=Connection()
            )


if __name__ == "__main__":
    unittest.main()
