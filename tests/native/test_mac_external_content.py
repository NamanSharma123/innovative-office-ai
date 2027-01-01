# ruff: noqa: S603, S607 - every command here is fixed; paths come from this test
"""ADR 0003, gate G3 on Mac: documents that refer to a remote address, with the validator bypassed.

Opening files from elsewhere stays off in the product. This test hands synthetic files straight to the packaged
editor. The address is one HTTP server on this computer. It is not a packet capture: DNS and other hosts are not seen.

Silence counts as blocking only where the SAME file made a request in a control. The control is the same editor
source without its start-up sandbox check, in a sandbox that leaves this computer's own addresses open. It is built
in a temporary folder. On LibreOffice 26.8.3.1 for Mac only linked video makes a request (measured 2027-01-01, also
with links allowed, a trusted folder and an open host list). The other files have NO WORKING CONTROL.

Needs IOAI_TEST_BUNDLE, and for the control clang and build/lo-test/include.
"""
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/engine"))
HEADERS = ROOT / "build/lo-test/include"
WITH_CONTROL = ("pptx-media", "odp-media")
LOOPBACK_OPEN = """(version 1)(allow default)(deny network*)
(allow network* (local ip "localhost:*"))(allow network-outbound (remote ip "localhost:*"))"""
CHECK = "!isolated(atoi(argv[3]))"


@unittest.skipUnless(sys.platform == "darwin" and os.getenv("IOAI_TEST_BUNDLE"), "requires local Apple bundle")
class ExternalContentTests(unittest.TestCase):
    def setUp(self):
        import django

        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
        django.setup()
        from link_fixtures import FIXTURES, PNG

        from engine import mac_live
        from engine.mac_bundle import bundle_paths

        self.fixtures, self.live = FIXTURES, mac_live
        self.helper, self.engine = bundle_paths(Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True))
        self.enterContext(patch.object(mac_live.office, "paths", return_value=(self.helper, self.engine)))
        self.seen = seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path.split("/")[1])
                self.send_response(200)
                self.send_header("Content-Length", str(len(PNG)))
                self.end_headers()
                if self.command == "GET":
                    self.wfile.write(PNG)

            do_HEAD = do_OPTIONS = do_PROPFIND = do_GET

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def build(self, folder, name):
        return self.fixtures[name][1](Path(folder), f"http://127.0.0.1:{self.server.server_address[1]}/{name}/x.png")

    def show(self, name):
        """Load, draw and export, so that a linked part is needed."""
        with tempfile.TemporaryDirectory() as folder:
            file = self.build(folder, name)
            ending = "" if file.suffix in (".docx", ".xlsx", ".pptx") else file.suffix
            session = self.live.Session(self.fixtures[name][0], "", 0, "plain", file.read_bytes(), ending=ending)
            try:
                done = [session.send(step)["result"] for step in ("view", "pdf")]
                time.sleep(1.5)
                return done
            finally:
                session.close()

    def test_the_validator_refuses_every_file(self):
        from engine import validator

        for name in self.fixtures:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                self.assertFalse(validator.validate_file(self.build(folder, name)).accepted)

    def test_the_editor_makes_no_request(self):
        with ThreadPoolExecutor(4) as pool:
            for name, done in zip(self.fixtures, pool.map(self.show, self.fixtures), strict=True):
                with self.subTest(name):
                    self.assertEqual(done, ["ok", "ok"])
        self.assertEqual(self.seen, [])

    def test_control_the_same_editor_without_the_sandbox_fetches_linked_video(self):
        if not HEADERS.is_dir():
            self.skipTest("NOT RUN: LibreOfficeKit headers are missing")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source = ROOT / "apps/desktop/native"
        text = (source / "macos_office.cpp").read_text(encoding="utf-8")
        self.assertEqual(text.count(CHECK), 1)
        changed, control = Path(folder.name) / "control.cpp", Path(folder.name) / "control"
        changed.write_text(text.replace(CHECK, f"(false && {CHECK})"), encoding="utf-8")
        subprocess.run(["/usr/bin/clang++", "-std=c++17", "-I", str(HEADERS), "-I", str(source), str(changed),
                        "-o", str(control)], check=True)

        def start(command, **options):
            arguments = command[command.index(str(self.helper)) + 1:]
            return subprocess.Popen(["/usr/bin/sandbox-exec", "-p", LOOPBACK_OPEN, str(control), *arguments], **options)

        fake = types.SimpleNamespace(**{**vars(subprocess), "Popen": start})
        with patch.object(self.live.office, "subprocess", fake):
            for name in WITH_CONTROL:
                with self.subTest(name):
                    self.assertEqual(self.show(name), ["ok", "ok"])
                    self.assertIn(name, self.seen)


if __name__ == "__main__":
    unittest.main()
