"""Synthetic mount table and private GTK profile checks."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ioai_launcher.linux_window import preview_profile
from ioai_launcher.local_volume import linux_local


class OfflineStorage(unittest.TestCase):
    def test_exact_mount_only(self):
        for fs in ("cifs", "nfs4", "fuse.sshfs", "overlay", "unknown"):
            mounts = f"11 2 8:1 / / rw - ext4 /dev/root rw\n111 11 9:0 / /db rw - {fs} share rw"
            self.assertTrue(linux_local("11", mounts))
            self.assertFalse(linux_local("111", mounts))
            self.assertFalse(linux_local("1", mounts))
        self.assertFalse(linux_local("11", "11 missing"))

    def test_preview_reuse(self):
        if os.name == "nt":
            self.assertFalse(preview_profile(Path.cwd()))
            return
        with tempfile.TemporaryDirectory(dir=Path.home().resolve()) as root, patch.object(
            Path, "home", return_value=Path(root)
        ), patch("ioai_launcher.app_dirs.local_volume", return_value=True):
            profile = Path(root) / ".ioai-gtk-preview"
            with patch("ioai_launcher.app_dirs.local_volume", return_value=False):
                self.assertFalse(preview_profile(profile))
                self.assertFalse(profile.exists())
            self.assertTrue(preview_profile(profile))
            saved = profile / "settings.json"
            saved.write_bytes(b"{}")
            saved.chmod(0o600)
            self.assertTrue(preview_profile(profile))
            other = Path(root) / "unrelated"
            other.mkdir()
            (other / "data").touch()
            self.assertFalse(preview_profile(other))
            link = profile / "linked"
            link.symlink_to(other)
            self.assertFalse(preview_profile(profile))
            link.unlink()
            (profile / ".gtk-preview-v1").unlink()
            self.assertFalse(preview_profile(profile))
            self.assertEqual(saved.read_bytes(), b"{}")
