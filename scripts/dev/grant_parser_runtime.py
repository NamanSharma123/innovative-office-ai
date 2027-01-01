"""Developer step for running from source: lets the parser container read the program files it needs.

    .venv\\Scripts\\python.exe scripts\\dev\\grant_parser_runtime.py

Adds one read-and-execute entry, for a capability that only this product's containers hold, to the project's Python
interpreter, its virtual environment's packages and `apps/backend`. An installed copy gets the same from its installer.
Folders named on the command line, such as the one that holds the office engine, get the same entry. Nothing else on
the computer is changed.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps" / "backend"), str(ROOT / "apps" / "desktop")]

from jobs import appcontainer  # noqa: E402
from jobs.parser_boundary import runtime_folders  # noqa: E402


def main() -> int:
    _, sid = appcontainer.runtime_capability()
    print("capability", sid)
    for folder in (*runtime_folders(), *(Path(name).resolve(strict=True) for name in sys.argv[1:])):
        appcontainer.grant(folder, sid, "(RX)")
        print("granted read:", folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
