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


def _keep_open(descriptor: int) -> None:
    """Stops the handle behind `descriptor` from being closed when the descriptor is pointed elsewhere.

    The process was started with that handle as its standard output. Closing it makes PDFium fail to start in a packaged
    program inside the parser container (Windows error 1114, found and reproduced on 2026-12-07; ADR 0006).
    """
    if sys.platform != "win32":
        return
    import ctypes
    import msvcrt

    protect_from_close = 2
    set_information = ctypes.WinDLL("kernel32", use_last_error=True).SetHandleInformation
    set_information.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32)
    set_information(msvcrt.get_osfhandle(descriptor), protect_from_close, protect_from_close)


def main() -> int:
    from core.local_network import install

    install()
    request = json.loads(sys.stdin.readline())
    # Keep a private handle for the protocol so that library output cannot corrupt it.
    channel: IO[str] = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n")
    try:
        null = os.open(os.devnull, os.O_WRONLY)
    except PermissionError:
        # Some Windows versions do not let a container open the null device (seen on Windows Server, 2027-01-01).
        # Every launcher gives the worker that same device as its error output.
        null = os.dup(sys.stderr.fileno())
    _keep_open(sys.stdout.fileno())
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
