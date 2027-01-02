"""Portable GTK policy and callback tests. Does not simulate native acceptance."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from core import runtime
from ioai_launcher import linux_window as shell


class LinuxWindowPolicy(unittest.TestCase):
    def setUp(self):
        self.session = runtime.Session(48123, runtime.new_token())
        runtime.configure(self.session)
        self.addCleanup(runtime.configure, None)

    def test_only_shell_document_and_hash_routes(self):
        origin = self.session.origin
        self.assertTrue(shell.allow_document(origin + "/#/settings", self.session))
        for uri in (origin, origin + "/api/v1/health/", origin + "/?query", "file:///tmp/foo",
                    "http://127.0.0.1:48124/", "https://example.invalid/", origin + "@example.invalid/"):
            self.assertFalse(shell.allow_document(uri, self.session))

    def test_the_logo_of_the_built_pages(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertIsNone(shell.logo(home))
        (home / "assets").mkdir()
        (home / "assets/logo-abc.png").write_bytes(b"")
        self.assertEqual(shell.logo(home), str(home / "assets/logo-abc.png"))

    def test_ephemeral_cookie_is_native_and_bound_to_launch(self):
        soup = Mock()
        cookie = shell.cookie_for_session(self.session, soup)
        name, value, host, path, lifetime = soup.Cookie.new.call_args.args
        self.assertEqual((name, host, path, lifetime), (runtime.COOKIE_NAME, "127.0.0.1", "/api/v1/", -1))
        cookie.set_http_only.assert_called_once_with(True)
        cookie.set_same_site_policy.assert_called_once_with(soup.SameSitePolicy.STRICT)
        self.assertTrue(runtime.cookie_session_valid(value, shell.AGENT))
        self.assertFalse(runtime.cookie_session_valid(value, "other"))
        runtime.configure(None)
        self.assertFalse(runtime.cookie_session_valid(value, shell.AGENT))
        with self.assertRaises(RuntimeError):
            shell.cookie_for_session(self.session, soup)

    def test_guard_blocks_popups_and_waits_for_cookie(self):
        state = {"loaded": False, "ready": False, "failed": False}
        kinds = SimpleNamespace(NAVIGATION_ACTION=1, RESPONSE=2)
        backend = SimpleNamespace(BrowserView=object, webkit=SimpleNamespace(PolicyDecisionType=kinds))
        cls = shell._guarded_view(backend, Mock(), self.session, state)
        host = object.__new__(cls)
        host.webview = Mock()
        decision = Mock()
        action = decision.get_navigation_action()
        action.get_frame_name.return_value = None
        action.get_request().get_uri.return_value = self.session.origin + "/"
        host.on_navigation(None, decision, 1)
        decision.ignore.assert_called_once()
        host.ready(Mock(), object())
        host.webview.load_uri.assert_called_once_with(self.session.origin + "/")
        host.on_navigation(None, decision, 1)
        decision.use.assert_called_once()
        host.on_navigation(None, decision, 3)
        self.assertEqual(decision.ignore.call_count, 2)
        action.get_frame_name.return_value = "_blank"
        host.on_navigation(None, decision, 1)
        self.assertEqual(decision.ignore.call_count, 3)
