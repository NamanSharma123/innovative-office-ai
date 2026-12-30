"""Synthetic files only. Optional Keychain probe uses its own disposable service."""
import os
import secrets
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
    def test_keychain(self):
        import Security as sec

        service = "com.innovativeofficeai.test." + secrets.token_hex(16)
        with patch.object(copies, "_SERVICE", service):
            try:
                self.assertEqual(copies.key(True), copies.key(False))
            finally:
                sec.SecItemDelete({sec.kSecClass: sec.kSecClassGenericPassword, sec.kSecAttrService: service})
