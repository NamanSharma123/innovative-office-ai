"""The office engine on Linux, for one document: closed in first, then the engine is loaded into this process.

The same Landlock and seccomp walls as `linux_worker`: no network, no new process, nothing readable except program
files, fonts and this document's own folder. The editor is a library, not a program, because a new program could not be
started after the walls are up. Its protocol on standard input and output is that of macos_live.hpp.
"""

import json
import os
import sys
from pathlib import Path

VARIABLE = "IOAI_OFFICE"
MEMORY = 2 * 1024 * 1024 * 1024
FONTS = tuple(map(Path, ("/etc/fonts", "/usr/share/fonts", "/usr/share/fontconfig", "/var/cache/fontconfig")))


def command(helper: Path, engine: Path, job: Path, *arguments: str) -> tuple[list[str], dict[str, str]]:
    """How to start it. `arguments`: the port of the network check, the kind, the page and the mode."""
    from jobs.process_runner import BACKEND_ROOT, python_command

    environment = {
        "HOME": str(job), "TMPDIR": str(job), "XDG_CACHE_HOME": str(job), "XDG_CONFIG_HOME": str(job),
        "PATH": "/usr/bin:/bin", "USER": "office", "LANG": "C.UTF-8",
        VARIABLE: json.dumps([str(helper), str(engine), str(job), *arguments]),
    }
    if not getattr(sys, "frozen", False):
        environment["PYTHONPATH"] = str(BACKEND_ROOT)
    return python_command("jobs.linux_office"), environment


def main() -> int:
    import ctypes

    from jobs.linux_worker import restrict

    try:
        helper, engine, job, *arguments = json.loads(os.environ.pop(VARIABLE))
        folder = Path(job)
        restrict(folder, MEMORY, (Path(helper), Path(engine), *(path for path in FONTS if path.exists())), moves=True)
    except (OSError, ValueError, KeyError):
        return 3
    given = [b"ioai-office", os.fsencode(engine), folder.as_uri().encode(), *(item.encode() for item in arguments)]
    library = ctypes.CDLL(helper)
    return int(library.main(len(given), (ctypes.c_char_p * (len(given) + 1))(*given, None)))


if __name__ == "__main__":
    sys.exit(main())
