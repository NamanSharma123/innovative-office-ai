"""Fail closed when application storage cannot be tied to a local volume."""
import os
import sys
from pathlib import Path

# Only accepted local Linux filesystems. Unknown, network, FUSE and overlay
# mounts require separate review of persistence and SQLite locking semantics.
_LOCAL_FS = frozenset({"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs"})


def linux_local(mount_id: str, mounts: str) -> bool:
    for line in mounts.splitlines():
        fields = line.split()
        if fields and fields[0] == mount_id:
            _, _, details = line.partition(" - ")
            return bool(details and details.split()[0] in _LOCAL_FS)
    return False


def local_volume(path: Path) -> bool:
    if sys.platform == "win32":
        import ctypes

        return bool(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 3)
    try:
        while not path.exists():
            if path == path.parent:
                return False
            path = path.parent
        if sys.platform == "darwin":
            import Foundation

            key = Foundation.NSURLVolumeIsLocalKey
            url = Foundation.NSURL.fileURLWithPath_(str(path))
            values, error = url.resourceValuesForKeys_error_([key], None)
            return bool(error is None and values and values.get(key))
        if sys.platform.startswith("linux"):
            # Query the kernel's actual mount ID, including nested bind mounts.
            fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            try:
                info = Path(f"/proc/self/fdinfo/{fd}").read_text(encoding="ascii")
                mounts = Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="surrogateescape")
                for line in info.splitlines():
                    if line.startswith("mnt_id:"):
                        return linux_local(line.partition(":")[2].strip(), mounts)
            finally:
                os.close(fd)
    except (OSError, ImportError, ValueError):
        return False
    return False
