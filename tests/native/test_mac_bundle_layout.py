"""Portable checks of the private bundle layout, never a claim of native execution."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import mac_documents
from engine.mac_bundle import SIGNER, bundle_paths, ensure_engine, verify_engine


class MacBundleLayoutTests(unittest.TestCase):
    def test_moved_app_keeps_both_engine_paths_inside_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory).resolve() / "Customer Apps" / "Innovative Office AI.app"
            helper, office = bundle_paths(app)
            self.assertEqual(helper, app / "Contents/Helpers/ioai-office")
            self.assertEqual(office, app / "Contents/Helpers/LibreOffice.app")
            executable = app / "Contents/MacOS/Innovative Office AI"
            executable.parent.mkdir(parents=True)
            executable.touch()
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(executable)):
                self.assertEqual(mac_documents.paths(), (helper, office))

    def test_missing_or_linked_engine_never_runs_codesign(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            target = root / "LibreOffice.app"
            with patch("engine.mac_bundle.subprocess.run") as run:
                with self.assertRaises(ValueError):
                    verify_engine(target)
                other = root / "system-office"
                other.mkdir()
                try:
                    target.symlink_to(other, target_is_directory=True)
                except OSError:
                    # Windows may prohibit symlink creation for ordinary users.
                    with patch.object(Path, "is_symlink", return_value=True), self.assertRaises(ValueError):
                        verify_engine(target)
                else:
                    with self.assertRaises(ValueError):
                        verify_engine(target)
                run.assert_not_called()

    def test_pinned_engine_identity_is_required(self):
        with tempfile.TemporaryDirectory() as directory:
            office = Path(directory).resolve() / "LibreOffice.app"
            office.mkdir()
            with patch("engine.mac_bundle.subprocess.run") as run:
                verify_engine(office)
                run.assert_called_once_with(
                    ["/usr/bin/codesign", "--verify", "--deep", "--strict", SIGNER, str(office)],
                    check=True, timeout=30, capture_output=True,
                )
                run.side_effect = subprocess.CalledProcessError(1, "codesign")
                with self.assertRaises(subprocess.CalledProcessError):
                    verify_engine(office)

    def test_an_unchanged_engine_is_checked_once_and_a_changed_one_again(self):
        with tempfile.TemporaryDirectory() as directory:
            office = Path(directory).resolve() / "LibreOffice.app"
            (office / "Contents").mkdir(parents=True)
            part = office / "Contents/library.dylib"
            part.write_bytes(b"aaaa")
            with patch("engine.mac_bundle.subprocess.run") as run:
                for _ in range(3):
                    ensure_engine(office)
                self.assertEqual(run.call_count, 1)
                times = part.stat()
                part.write_bytes(b"bbbb")  # the same size, and the old times put back
                os.utime(part, ns=(times.st_atime_ns, times.st_mtime_ns))
                ensure_engine(office)
                self.assertEqual(run.call_count, 2)
                (office / "Contents/extra.dylib").write_bytes(b"x")
                run.side_effect = subprocess.CalledProcessError(1, "codesign")
                for _ in range(2):  # a refusal is not remembered as a pass
                    with self.assertRaises(subprocess.CalledProcessError):
                        ensure_engine(office)
                self.assertEqual(run.call_count, 4)
                run.side_effect = lambda *_, **__: part.write_bytes(b"cccc")
                with self.assertRaises(ValueError):
                    ensure_engine(office)

    def test_frozen_build_does_not_fall_back_to_sibling_engine(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            app = root / "Innovative Office AI.app"
            executable = app / "Contents/MacOS/Innovative Office AI"
            executable.parent.mkdir(parents=True)
            executable.touch()
            legacy = root / "Engine/LibreOffice.app"
            legacy.mkdir(parents=True)
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(executable)):
                _, engine = mac_documents.paths()
                self.assertFalse(engine.exists())
                self.assertEqual(engine, app / "Contents/Helpers/LibreOffice.app")
                self.assertNotEqual(engine, legacy)

    def test_embedding_never_re_signs_vendor_engine(self):
        # Import build helper without running PyInstaller or any macOS command.
        import importlib.util

        script = Path(__file__).resolve().parents[2] / "scripts/packaging/build_macos_app.py"
        spec = importlib.util.spec_from_file_location("mac_builder", script)
        assert spec is not None and spec.loader is not None
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            app = root / "Innovative Office AI.app"
            _, engine = bundle_paths(app)
            source = root / "vendor/LibreOffice.app"
            calls = []
            with (
                patch("engine.mac_bundle.verify_engine", side_effect=lambda path: calls.append(("verify", path))),
                patch.object(builder.subprocess, "run", side_effect=lambda args, **kw: calls.append(args)),
            ):
                builder.embed_office_engine(app, source)
            self.assertEqual(calls, [
                ("verify", source),
                ["/usr/bin/ditto", str(source), str(engine)],
                ("verify", engine),
                ["/usr/bin/codesign", "--force", "--sign", "-", str(app)],
                ("verify", engine),
            ])
