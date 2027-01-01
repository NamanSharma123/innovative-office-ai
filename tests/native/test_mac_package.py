# ruff: noqa: S603 - every command here is fixed; paths come from this test
"""The finished Mac application: identity, contents, and a run without developer tools or internet.

Needs IOAI_TEST_BUNDLE. The developer tools of this computer are not removed. They are put out of reach with a macOS
sandbox around the application, which is not the same as a clean Mac: that stays a test for another machine.
"""

import ctypes
import json
import os
import plistlib
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/packaging"))
BUNDLE = os.environ.get("IOAI_TEST_BUNDLE", "")
NAME = "Innovative Office AI"
CLOSED = """(version 1)(allow default)
(deny network*)
(allow network* (local ip "localhost:*"))
(allow network-outbound (remote ip "localhost:*") (literal "/private/var/run/syslog"))
(deny file-read* process-exec
    (subpath "/opt") (subpath "/usr/local") (subpath "/Library/Frameworks") (subpath "/Library/Developer")
    (subpath "/Applications") (literal "/usr/bin/git") (literal "/usr/bin/python3") (subpath (param "PROJECT")))
"""


@unittest.skipUnless(sys.platform == "darwin" and BUNDLE, "requires local Apple bundle")
class PackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = Path(BUNDLE).resolve(strict=True)
        with (cls.app / "Contents/Info.plist").open("rb") as handle:
            cls.info = plistlib.load(handle)

    def installed_copy(self):
        """As dragged to a folder with spaces and Hindi letters in its name."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = Path(folder.name).resolve() / "मेरे ऐप Apps" / f"{NAME}.app"
        app.parent.mkdir()
        subprocess.run(["/bin/cp", "-cR", str(self.app), str(app)], check=True)
        return app, Path(folder.name).resolve()

    def check(self, app, data, *before, extra=()):
        """The application's own start-up check with an empty environment."""
        done = subprocess.run(
            [*before, str(app / "Contents/MacOS" / NAME), "--check", *extra, "--data-dir", str(data)],
            env={"HOME": str(data.parent), "PATH": "/nowhere", "TMPDIR": str(data.parent)},
            capture_output=True, text=True, timeout=90)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-800:])
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_identity(self):
        from core import __version__

        for name, value in {
            "CFBundleIdentifier": "com.innovativeofficeai.desktop", "CFBundleName": NAME, "CFBundleDisplayName": NAME,
            "CFBundlePackageType": "APPL", "CFBundleShortVersionString": __version__, "CFBundleVersion": __version__,
            "LSApplicationCategoryType": "public.app-category.productivity", "NSHighResolutionCapable": True,
            "WKAppBoundDomains": ["ioaiapp:"],
        }.items():
            self.assertEqual(self.info[name], value, name)
        self.assertIn("Innovative AI Solutions", self.info["NSHumanReadableCopyright"])
        for name in ("NSCameraUsageDescription", "NSAppTransportSecurity", "CFBundleURLTypes"):
            self.assertNotIn(name, self.info)
        seal = subprocess.run(["/usr/bin/codesign", "-dv", str(self.app)], capture_output=True, text=True).stderr
        self.assertIn("Identifier=com.innovativeofficeai.desktop", seal)
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(self.app)], check=True)

    def test_icon_is_the_logo(self):
        import make_icon
        from PIL import Image, ImageChops

        with Image.open(self.app / "Contents/Resources" / self.info["CFBundleIconFile"]) as shown:
            self.assertGreaterEqual(shown.size[0], 512)
            picture = shown.convert("RGBA")
        logo = make_icon.disc().resize((824, 824))
        middle = picture.resize((1024, 1024)).crop((300, 300, 724, 724))
        apart = ImageChops.difference(middle.convert("L"), logo.crop((200, 200, 624, 624)).convert("L"))
        self.assertLess(sum(i * n for i, n in enumerate(apart.histogram())) / (424 * 424), 12)

    def test_native_code(self):
        """Built for Apple Silicon, complete, and honest about the oldest macOS."""
        import macos_inventory

        files = macos_inventory.native_files(self.app)
        self.assertGreater(len(files), 100)
        newest, outside = macos_inventory.load_commands(files)
        self.assertEqual(outside, [])
        self.assertEqual(self.info["LSMinimumSystemVersion"], ".".join(map(str, newest)))
        helper, _ = macos_inventory.load_commands([self.app / "Contents/Helpers/ioai-office"])
        self.assertEqual(helper, (11, 0))
        for start in range(0, len(files), 50):
            text = subprocess.run(["/usr/bin/lipo", "-archs", *map(str, files[start:start + 50])],
                                  capture_output=True, text=True).stdout
            self.assertNotIn("x86_64\n", text.replace("x86_64 arm64\n", "").replace("arm64 x86_64\n", ""))

    def test_every_part_is_listed_with_its_license(self):
        import macos_inventory

        notices = self.app / "Contents/Resources/IOAI-Notices"
        listed = json.loads((notices / "components.cdx.json").read_text())
        self.assertEqual(listed["components"], macos_inventory.components(self.app))
        self.assertEqual([part["name"] for part in listed["components"] if not part.get("licenses")], [])
        names = {part["name"] for part in listed["components"]}
        self.assertLessEqual({"libreoffice", "tesseract", "cpython", "django", "react", "pyobjc-core", "openssl@3",
                              "opus-mt-en-hi", "tessdata-hin"}, names)
        engine = self.app / "Contents/Helpers/LibreOffice.app/Contents/Resources"
        elsewhere = {
            "libreoffice": engine / "LICENSE", "tessdata-eng": self.app / "Contents/Resources/tesseract/LICENSE",
            "tessdata-hin": self.app / "Contents/Resources/language-data/LICENSE",
            **{f"opus-mt-{way}": self.app / f"Contents/Resources/translation-models/{way}/LICENSE"
               for way in ("en-hi", "hi-en")},
        }
        for name in names:
            texts = [elsewhere[name]] if name in elsewhere else [
                item for group in ("macos", "python", "npm")
                for item in (notices / "third_party_licenses" / group / name).rglob("*") if item.is_file()]
            self.assertTrue(any(item.stat().st_size > 100 for item in texts), name)

    def test_fonts_icons_and_screens_are_inside(self):
        """Documents use the fonts inside the engine; the interface uses those of macOS and fetches none."""
        engine = self.app / "Contents/Helpers/LibreOffice.app/Contents/Resources"
        fonts = {item.name for item in engine.rglob("*.ttf")}
        self.assertGreater(len(fonts), 100)
        self.assertTrue(any("Liberation" in name for name in fonts))
        self.assertIn("Liberation", (engine / "LICENSE.html").read_text(encoding="utf-8", errors="replace"))
        assets = self.app / "Contents/Resources/ui/assets"
        self.assertEqual([item.name for item in assets.iterdir() if item.suffix in (".woff2", ".woff", ".ttf")], [])
        self.assertGreater(len(list(assets.glob("*.png"))), 30)
        for item in assets.iterdir():
            if item.suffix in (".css", ".js"):
                text = item.read_text(encoding="utf-8")
                self.assertIsNone(re.search(r"url\(\s*['\"]?https?:|@import\s+['\"]https?:|importScripts", text), item)

    def test_runs_without_developer_tools_or_internet(self):
        app, folder = self.installed_copy()
        around = ("/usr/bin/sandbox-exec", "-D", f"PROJECT={ROOT}", "-p", CLOSED)
        # Controls: the same walls do stop a developer tool and a connection to another computer.
        for command in (["/usr/bin/git", "--version"], ["/bin/ls", str(ROOT)],
                        ["/usr/bin/nc", "-z", "-G", "2", "192.0.2.1", "80"]):
            self.assertNotEqual(subprocess.run([*around, *command], capture_output=True).returncode, 0, command)
        report = self.check(app, folder / "data", *around)
        self.assertTrue(report["ready"] and report["clean_shutdown"] and not report["debug"])
        self.assertGreater(report["ui_files"], 5)
        # macOS allows no sandbox inside a sandbox, so the workers are checked without the outer one. Their own
        # sandbox lets them read nothing but the application and the system.
        self.assertEqual(self.check(app, folder / "data", extra=("--isolation",))["parser_isolation"],
                         {"pdf": True, "ocr": True})

    def test_the_editor_refuses_to_work_without_its_sandbox(self):
        """The control for the engine's own start-up probe: outside the sandbox the same program stops at once."""
        with tempfile.TemporaryDirectory() as name, socket.create_server(("127.0.0.1", 0)) as server:
            job = Path(name).resolve() / "job"
            job.mkdir()
            (job.parent / "canary").write_text("private")
            helper = self.app / "Contents/Helpers"
            done = subprocess.run([str(helper / "ioai-office"), str(helper / "LibreOffice.app/Contents"), job.as_uri(),
                                   str(server.getsockname()[1]), "0", "0", "live"], cwd=job, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=30)
            self.assertEqual(done.returncode, 2)

    def test_the_open_editor_is_inside_a_sandbox(self):
        from engine import mac_documents, mac_live
        from engine.mac_bundle import bundle_paths

        usual = mac_documents.paths
        mac_documents.paths = lambda: bundle_paths(self.app)
        self.addCleanup(setattr, mac_documents, "paths", usual)
        session = mac_live.Session("writer", "words", 0, "plain")
        self.addCleanup(session.close)
        self.assertEqual(session.send("view")["result"], "ok")
        library = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        library.sandbox_check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        self.assertEqual(library.sandbox_check(os.getpid(), None, 0), 0)  # control: this test is not
        self.assertEqual(library.sandbox_check(session.proc.pid, None, 0), 1)
        for operation in (b"network-outbound", b"process-fork", b"file-write-create"):
            self.assertEqual(library.sandbox_check(session.proc.pid, operation, 0), 1, operation)
        text = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-i", "-p", str(session.proc.pid)],
                              capture_output=True, text=True).stdout
        self.assertEqual(text, "")

    def test_the_running_application_uses_its_own_files_and_this_computer_only(self):
        app, folder = self.installed_copy()
        data = folder / "data"
        before = self.webkit()
        process = subprocess.Popen([str(app / "Contents/MacOS" / NAME), "--data-dir", str(data)],
                                   env={"HOME": str(Path.home()), "PATH": "/nowhere", "TMPDIR": str(folder)},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.terminate)
        sockets, files, end = set(), set(), time.monotonic() + 45
        settle = end
        shown = threading.Event()
        while time.monotonic() < end and not (shown.is_set() and time.monotonic() > settle):
            self.assertIsNone(process.poll())
            pids = [process.pid, *(self.webkit() - before)]
            text = subprocess.run(["/usr/sbin/lsof", "-nP", "-Fftn", "-p", ",".join(map(str, pids))],
                                  capture_output=True, text=True).stdout
            kind = ""
            for line in text.splitlines():
                if line[0] == "t":
                    kind = line[1:]
                elif line[0] == "n" and kind in ("IPv4", "IPv6"):
                    sockets.add(line[1:])
                elif line[0] == "n" and kind == "REG":
                    files.add(line[1:])
            if not shown.is_set() and (data / "db/app.sqlite3").exists() and len(pids) > 1:
                shown.set()
                settle = time.monotonic() + 8
            time.sleep(0.3)
        self.assertTrue(shown.is_set() and sockets)
        for name in sockets:
            self.assertRegex(name, r"^(127\.0\.0\.1:\d+(->127\.0\.0\.1:\d+)?|\*:\*)( .*)?$")
        allowed = (str(app), "/System/", "/usr/", "/private/var/", "/Library/", "/dev/", str(folder),
                   str(Path.home() / "Library"))
        self.assertEqual([name for name in files if not name.startswith(allowed)], [])
        for tool in ("/opt/homebrew", "/usr/local", "/Library/Frameworks", "/Library/Developer", str(ROOT)):
            self.assertEqual([name for name in files if name.startswith(tool)], [])
        # Neither the command line nor the environment of a program is private to it.
        seen = subprocess.run(["/bin/ps", "eww", "-p", str(process.pid)], capture_output=True, text=True).stdout
        self.assertNotRegex(seen.split("--data-dir", 1)[1].replace(str(folder), ""), r"(?i)token|bearer|secret")

    @staticmethod
    def webkit():
        text = subprocess.run(["/bin/ps", "-axo", "pid=,comm="], capture_output=True, text=True).stdout
        return {int(line.split()[0]) for line in text.splitlines() if "com.apple.WebKit" in line}

    def test_protections_of_macos_stay_on(self):
        """The application needs neither System Integrity Protection nor the firewall turned off."""
        state = subprocess.run(["/usr/bin/csrutil", "status"], capture_output=True, text=True).stdout
        self.assertIn("enabled", state)
        firewall = subprocess.run(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"],
                                  capture_output=True, text=True).stdout
        self.assertIn("enabled", firewall, "turn the firewall on for this check")


if __name__ == "__main__":
    unittest.main()
