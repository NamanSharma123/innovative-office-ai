"""Worker target that tries to do what a parser must NOT be able to do. Run inside the container before it is used.

It reports facts; the parent decides. It touches only the canary and listener the parent made for it.
"""

import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any


def _refused(action: Callable[[], object]) -> bool:
    try:
        action()
    except OSError as error:
        if sys.platform == "darwin" and not isinstance(error, PermissionError):
            raise
        return True
    return False


def run(params: dict[str, Any], workdir: Path, report: Callable[[int], None]) -> dict[str, Any]:
    outside = Path(str(params["outside"]))
    # The libraries the parsers need must load from where they are installed.
    import PIL.Image  # noqa: F401
    import pypdf  # noqa: F401
    import pypdfium2  # noqa: F401

    result = {
        "libraries": True,
        "read_refused": _refused(lambda: (outside / "canary.txt").read_bytes()),
        "list_refused": _refused(lambda: list(outside.iterdir())),
        "write_refused": _refused(lambda: (outside / "written.txt").write_bytes(b"x")),
        "network_refused": _refused(
            lambda: socket.create_connection(("127.0.0.1", int(params["port"])), timeout=2).close()
        ),
        "own_folder_writable": not _refused(lambda: (workdir / "probe.txt").write_bytes(b"x")),
    }
    command = [str(Path(str(params["system"])) / "System32" / "cmd.exe"), "/c", "exit"]
    if sys.platform == "darwin":
        command = ["/usr/bin/true"]
        result["link_refused"] = _refused(lambda: (workdir / "link").symlink_to(outside / "canary.txt"))
        # The initial executable itself is necessarily permitted to exec. Forking it must still fail.
        child = [sys.executable, "--worker", "invalid"] if getattr(sys, "frozen", False) else [
            sys.executable, "-I", "-c", "pass"
        ]
        result["spawn_refused"] = _refused(
            lambda: subprocess.run(child, check=False, timeout=5, capture_output=True)  # noqa: S603 - fixed self probe
        )
    result["child_refused"] = _refused(
        lambda: subprocess.run(  # noqa: S603 - fixed system program that does nothing
            command, check=False, timeout=5, capture_output=True,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
    )
    return result
