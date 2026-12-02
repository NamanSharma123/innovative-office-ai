r"""EXPERIMENT ONLY. Runs under LibreOffice's Python inside (and outside) the AppContainer.

Which named-pipe names can the process create? Arguments: request.json result.json.
"""

import ctypes
import json
import os
import sys
from ctypes import wintypes
from pathlib import Path

ROOT = "\\\\.\\pipe\\"
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
kernel32.CreateNamedPipeW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    wintypes.DWORD, ctypes.c_void_p,
]
INVALID = wintypes.HANDLE(-1).value


def create(name):
    handle = kernel32.CreateNamedPipeW(ROOT + name, 3, 0, 8, 4096, 4096, 0, None)
    if handle in (None, INVALID):
        return {"created": False, "winerror": ctypes.get_last_error()}
    return {"created": True, "handle": handle}


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    tag = request["tag"]
    results = {}
    keep = []
    cases = [
        ("global name as LibreOffice uses it (OSL_PIPE_...)", "OSL_PIPE_" + tag + "_probe"),
        ("LOCAL prefix", "LOCAL\\ioai_" + tag),
    ]
    if request.get("own_namespace"):
        cases.append(("own AppContainerNamedObjects namespace", request["own_namespace"].replace("{tag}", tag)))
    for label, name in cases:
        outcome = create(name)
        keep.append(outcome.pop("handle", None))
        results[label] = outcome
    results["environment"] = {key: os.environ.get(key) for key in ("TEMP", "LOCALAPPDATA")}
    Path(sys.argv[2]).write_text(json.dumps(results), encoding="utf-8")


if __name__ == "__main__":
    main()
