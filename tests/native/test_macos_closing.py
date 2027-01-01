"""Closing with unsaved work, and what a crashed run leaves behind."""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ioai_launcher import run_temp


@unittest.skipUnless(sys.platform == "darwin", "macOS window test")
class Closing(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
        import django

        django.setup()
        from engine import mac_live

        self.live = mac_live

    def test_the_real_close_path_asks_only_when_work_is_unsaved(self):
        """Uses pywebview's own closing event, the one both the close button and Quit go through."""
        from webview.event import Event

        from ioai_launcher import macos

        closing = Event(None, True)
        closing += macos._may_close
        clean, dirty = SimpleNamespace(dirty=False), SimpleNamespace(dirty=True)
        for sessions, answer, asked, stays in (
            ({}, False, 0, False), ({"a": clean}, False, 0, False),
            ({"a": clean, "b": dirty}, False, 1, True), ({"a": dirty, "b": dirty}, True, 1, False),
        ):
            with self.subTest(sessions=len(sessions), answer=answer), patch.object(self.live, "_sessions", sessions), \
                    patch.object(macos, "_close_anyway", return_value=answer) as ask:
                self.assertEqual(closing.set(), stays)
                self.assertEqual(ask.call_count, asked)

    def test_the_native_question_defaults_to_going_back(self):
        import AppKit

        from ioai_launcher import macos

        AppKit.NSApplication.sharedApplication()
        seen = []

        def answer(alert):
            seen.append([str(button.title()) for button in alert.buttons()])
            seen.append(str(alert.buttons()[0].keyEquivalent()))
            return AppKit.NSAlertFirstButtonReturn

        real = AppKit.NSAlert

        class Quiet:
            """The real alert, with only the modal wait replaced."""

            @classmethod
            def alloc(cls):
                return cls()

            def init(self):
                self.alert = real.alloc().init()
                return self

            def __getattr__(self, name):
                return getattr(self.alert, name)

            def runModal(self):
                return answer(self.alert)

        with patch.object(AppKit, "NSAlert", Quiet):
            self.assertFalse(macos._close_anyway(2))
        self.assertEqual(seen, [["Go back", "Quit without saving"], "\r"])

    def test_only_folders_of_finished_runs_are_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            gone = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"],  # noqa: S603
                                  capture_output=True, text=True, check=True)
            crashed = root / f"run-{gone.stdout.strip()}-{'a' * 16}"
            (crashed / "live-office-x").mkdir(parents=True)
            (crashed / "live-office-x" / "draft.docx").write_bytes(b"private")
            mine = run_temp.open_run_folder(root)
            old, recent, other = root / "live-office-old", root / "live-office-new", root / "someone-else"
            for item in (old, recent, other):
                item.mkdir()
            for item in (old, other):
                os.utime(item, (time.time() - 90_000,) * 2)
            outside = root / "outside"
            outside.mkdir()
            (outside / "keep.txt").write_text("keep")
            (root / f"run-{gone.stdout.strip()}-{'b' * 16}").symlink_to(outside)
            self.assertEqual(run_temp.remove_leftovers(root), 2)
            self.assertFalse(crashed.exists() or old.exists())
            self.assertTrue(mine.is_dir() and recent.is_dir() and other.is_dir())
            self.assertEqual((outside / "keep.txt").read_text(), "keep")
            self.assertEqual(mine.stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
