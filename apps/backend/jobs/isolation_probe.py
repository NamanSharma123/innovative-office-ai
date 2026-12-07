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
    except OSError:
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
    result["child_refused"] = _refused(
        lambda: subprocess.run(  # noqa: S603 - fixed system program that does nothing
            command, check=False, timeout=5, capture_output=True,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
    )
    return result
