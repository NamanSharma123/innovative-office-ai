"""Entry point of a worker process. It never opens the database; the parent is the only writer.

Protocol: one JSON request on stdin; JSON lines on stdout: {"progress": n}, then {"result": {...}} or
{"error": "code"}. The target comes from the parent's registry, never from a client.
"""

import importlib
import json
import os
import sys
from pathlib import Path
from typing import IO, Any


def main() -> int:
    request = json.loads(sys.stdin.readline())
    # Keep a private handle for the protocol so that library output cannot corrupt it.
    channel: IO[str] = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n")
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, sys.stdout.fileno())

    def send(message: dict[str, Any]) -> None:
        channel.write(json.dumps(message, ensure_ascii=True) + "\n")
        channel.flush()

    try:
        module_name, function_name = request["target"].split(":")
        function = getattr(importlib.import_module(module_name), function_name)
        result = function(request["params"], Path(request["workdir"]), lambda value: send({"progress": int(value)}))
        send({"result": result})
    except MemoryError:
        send({"error": "out_of_memory"})
        return 1
    except Exception as error:
        # Only a fixed code crosses the boundary; exception text can contain document content or paths.
        code = getattr(error, "code", None)
        send({"error": code if isinstance(code, str) else "job_error"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
