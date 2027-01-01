"""Synthetic files only. Optional Keychain probe uses its own disposable service."""
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from engine import mac_checkpoints as copies


class Checkpoints(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder).resolve()
        self.store = copies.Store(self.root)
        self.uid = secrets.token_hex(16)
        self.enterContext(patch.object(copies, "key", return_value=secrets.token_bytes(32)))

    def test_restore_and_refuse_tampering(self):
        self.store.write("writer", self.uid, b"first")
        self.store.write("writer", self.uid, b"second")
        self.assertEqual(copies.Store(self.root).read("writer", self.uid), b"second")
        path = self.store.path("writer", self.uid)
        data = path.read_bytes()
        self.assertNotIn(b"second", data)
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        self.assertEqual(self.store.list_copies()["blocked"], 1)
        with self.assertRaises(ValueError):
            self.store.read("writer", self.uid)
        with self.assertRaises(ValueError):
            self.store.write("writer", self.uid, b"third")

    def test_capacity_and_failed_replacement(self):
        self.store.write("writer", self.uid, b"initial")
        for i in range(19):
            self.store.write("sheets", f"{i:032x}", b"other")
        with self.assertRaises(copies.RecoveryFull):
            self.store.write("slides", self.uid, b"extra")
        self.store.write("writer", self.uid, b"replacement")
        with patch("core.atomic.os.fsync", side_effect=OSError("storage full")), self.assertRaises(OSError):
            self.store.write("writer", self.uid, b"partial")
        self.assertEqual(self.store.read("writer", self.uid), b"replacement")
        self.assertEqual(len(self.store.list_copies()["copies"]), 20)
        self.assertFalse(list(self.store.folder.glob("*.partial")))

    def test_exit_during_replacement_preserves_committed_copy(self):
        self.store.write("writer", self.uid, b"committed")
        child = """
import os, sys
from pathlib import Path
from unittest.mock import patch
from engine import mac_checkpoints
with patch.object(mac_checkpoints, "key", return_value=sys.stdin.buffer.read(32)):
    store = mac_checkpoints.Store(Path(sys.argv[1]))
    with patch("core.atomic.os.fsync", side_effect=lambda fd: os._exit(42)):
        store.write("writer", sys.argv[2], b"interrupted")
"""
        result = subprocess.run(  # noqa: S603 - synthetic checkpoint process, no shell
            [sys.executable, "-c", child, str(self.root), self.uid], input=copies.key(False), timeout=30,
        )
        self.assertEqual(result.returncode, 42)
        reopened = copies.Store(self.root)
        self.assertEqual(reopened.read("writer", self.uid), b"committed")
        self.assertEqual(len(reopened.list_copies()["copies"]), 1)
        reopened.write("writer", self.uid, b"next")
        self.assertEqual(reopened.read("writer", self.uid), b"next")

    def test_power_cut_at_any_step_leaves_a_whole_copy(self):
        """The process stops dead at each step of a write. This is a simulation: no real power cut was made."""
        self.store.write("writer", self.uid, b"committed")
        steps = {
            "core.atomic.os.fsync": b"committed",             # written, not yet on the disk
            "core.atomic.fcntl_step": b"committed",           # in the drive's own memory
            "core.atomic._settle_folder": b"interrupted",     # renamed, the folder not yet on the disk
        }
        for step, expected in steps.items():
            with self.subTest(step=step):
                self.store.path("writer", self.uid).unlink()
                self.store.write("writer", self.uid, b"committed")
                child = """
import fcntl, os, sys
from pathlib import Path
from unittest.mock import patch
from engine import mac_checkpoints
step = sys.argv[3]
stop = lambda *ignored: os._exit(42)
target = patch.object(fcntl, "fcntl", stop) if step.endswith("fcntl_step") else patch(step, stop)
with patch.object(mac_checkpoints, "key", return_value=sys.stdin.buffer.read(32)):
    store = mac_checkpoints.Store(Path(sys.argv[1]))
    with patch.object(store, "_keep_version"), target:
        store.write("writer", sys.argv[2], b"interrupted")
"""
                result = subprocess.run(  # noqa: S603 - synthetic checkpoint process, no shell
                    [sys.executable, "-c", child, str(self.root), self.uid, step], input=copies.key(False), timeout=30,
                )
                self.assertEqual(result.returncode, 42)
                self.assertEqual(copies.Store(self.root).read("writer", self.uid), expected)

    def test_earlier_versions_are_kept_sparingly_and_opened(self):
        path = self.store.path("writer", self.uid)
        start = 1_700_000_000

        def save(text, minutes):
            self.store.write("writer", self.uid, text)
            os.utime(path, (start + minutes * 60,) * 2)

        for number, minutes in enumerate((0, 1, 2, 10, 20, 30, 40, 50, 60)):
            save(f"state {number}".encode(), minutes)
        kept = self.store.versions("writer", self.uid)
        self.assertEqual([(moment // 1000 - start) // 60 for moment in kept], [50, 40, 30, 20, 10])
        self.assertEqual(self.store.read_version("writer", self.uid, kept[0]), b"state 7")
        self.assertEqual(self.store.read("writer", self.uid), b"state 8")
        listed = self.store.list_copies()["copies"]
        self.assertEqual([item["versions"] for item in listed], [kept])
        # An unchanged document makes no new version, and one version cannot stand in for another.
        save(b"state 8", 90)
        self.assertEqual(self.store.versions("writer", self.uid), kept)
        first, second = (path.with_suffix(f".{moment}.version") for moment in kept[:2])
        second.write_bytes(first.read_bytes())
        with self.assertRaises(ValueError):
            self.store.read_version("writer", self.uid, kept[1])
        with self.assertRaises(ValueError):
            self.store.read_version("writer", self.uid, 10**14)
        self.store.remove("writer", self.uid)
        self.assertEqual(list(self.store.folder.iterdir()), [])

    def test_retention_spares_open_and_recent_copies(self):
        import time

        ages = {"a" * 32: 40, "b" * 32: 40, "c" * 32: 5}
        for uid, days in ages.items():
            self.store.write("sheets", uid, b"one")
            os.utime(self.store.path("sheets", uid), (time.time() - days * 86400 - 600,) * 2)
        self.assertEqual(self.store.expire(0, set()), 0)
        self.assertEqual(self.store.expire(30, {"b" * 32}), 1)
        self.assertEqual({item["document"] for item in self.store.list_copies()["copies"]}, {"b" * 32, "c" * 32})

    def test_moved(self):
        self.store.write("slides", self.uid, b"one")
        self.store.path("slides", self.uid).rename(self.store.path("writer", self.uid))
        self.assertEqual(self.store.list_copies()["copies"], [])

    def test_policy(self):
        from engine.macro_policy import current_policy

        for protection in ("protected", "missing", "unknown"):
            policy = current_policy(protection)
            self.assertFalse(policy.execution_enabled)
            self.assertEqual([item.id for item in policy.modes if item.available], ["disabled"])

    def test_receipts(self):
        self.store.receipt("writer", b"approved", issue=True)
        copies.Store(self.root).receipt("writer", b"approved", issue=False)
        for kind, data in (("writer", b"modified"), ("sheets", b"approved")):
            with self.assertRaises(ValueError):
                self.store.receipt(kind, data, issue=False)


@unittest.skipUnless(sys.platform == "darwin" and os.getenv("IOAI_TEST_BUNDLE"), "requires packaged worker")
class NativeChecks(unittest.TestCase):
    def test_worker(self):
        from docx import Document

        contents = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve() / "Contents"
        self.enterContext(patch.object(sys, "executable", str(contents / "MacOS/Innovative Office AI")))
        self.enterContext(patch.object(sys, "frozen", True, create=True))
        self.enterContext(patch.object(sys, "_MEIPASS", str(contents / "Frameworks"), create=True))
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "synthetic.docx"
            doc = Document()
            doc.add_paragraph("Hello भारत")
            doc.save(source)
            copies.validate("writer", source.read_bytes())
            with self.assertRaises(ValueError):
                copies.validate("writer", b"invalid")
            with zipfile.ZipFile(source, "a") as archive:
                archive.writestr("word/vbaProject.bin", b"synthetic inert marker")
            with self.assertRaises(ValueError):
                copies.validate("writer", source.read_bytes())
            from docx.opc.constants import RELATIONSHIP_TYPE

            doc.part.relate_to("https://example.invalid/image", RELATIONSHIP_TYPE.IMAGE, is_external=True)
            doc.save(source)
            with self.assertRaises(ValueError):
                copies.validate("writer", source.read_bytes())

    @unittest.skipUnless(os.getenv("IOAI_TEST_KEYCHAIN") == "1", "opt in to disposable Keychain test")
    def test_checkpoint_after_process_exit(self):
        import Security as sec
        from docx import Document

        service = "com.innovativeofficeai.test." + secrets.token_hex(16)
        child = """
import os, sys
from pathlib import Path
from engine import mac_checkpoints as copies
root = Path(sys.argv[1])
copies._SERVICE = sys.argv[2]
copies.Store(root).write("writer", sys.argv[3], (root / "draft.docx").read_bytes())
os._exit(42)
"""
        with tempfile.TemporaryDirectory() as folder, patch.object(copies, "_SERVICE", service):
            root = Path(folder).resolve()
            original = root / "draft.docx"
            doc = Document()
            doc.add_paragraph("Office test भारत")
            doc.save(original)
            uid = secrets.token_hex(16)
            try:
                process = subprocess.run(  # noqa: S603 - fixed test source with private paths
                    [sys.executable, "-c", child, str(root), service, uid], timeout=30,
                )
                self.assertEqual(process.returncode, 42)
                payload = copies.Store(root).read("writer", uid)
                self.assertEqual(payload, original.read_bytes())
                contents = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve() / "Contents"
                self.enterContext(patch.object(sys, "executable", str(contents / "MacOS/Innovative Office AI")))
                self.enterContext(patch.object(sys, "frozen", True, create=True))
                self.enterContext(patch.object(sys, "_MEIPASS", str(contents / "Frameworks"), create=True))
                copies.validate("writer", payload)
            finally:
                sec.SecItemDelete({sec.kSecClass: sec.kSecClassGenericPassword, sec.kSecAttrService: service})

    @unittest.skipUnless(os.getenv("IOAI_TEST_KEYCHAIN") == "1", "opt in to disposable Keychain test")
    def test_keychain(self):
        import Security as sec

        service = "com.innovativeofficeai.test." + secrets.token_hex(16)
        with patch.object(copies, "_SERVICE", service):
            try:
                self.assertEqual(copies.key(True), copies.key(False))
            finally:
                sec.SecItemDelete({sec.kSecClass: sec.kSecClassGenericPassword, sec.kSecAttrService: service})
