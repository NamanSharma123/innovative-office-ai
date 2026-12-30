"""Runs the document validator in its own process (see validator.validate_isolated).

Protocol as in jobs.worker_main: one JSON request line on standard input, one JSON line out. Standard library only.
It reads the file it is given and writes nothing.
"""

import json
import sys
from pathlib import Path

from engine.validator import Limits, validate_file


def main() -> int:
    from core.local_network import install

    install()
    request = json.loads(sys.stdin.readline())
    limits = Limits(**{key: int(value) for key, value in dict(request.get("limits", {})).items()})
    result = validate_file(Path(request["path"]), limits, bool(request.get("allow_macros", False)))
    sys.stdout.write(json.dumps({"result": result.to_json()}) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
