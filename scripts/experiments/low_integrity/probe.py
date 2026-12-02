"""EXPERIMENT ONLY. Runs under LibreOffice's Python at the integrity level under test. Standard library only.

Reads one JSON request on stdin and writes one JSON result. It touches only the canary paths, pipe,
listener and processes named in the request. Reading canaries stands in for reading user files.
"""

import ctypes
import json
import os
import socket
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path


def attempt(action):
    try:
        return action() or "allowed"
    except PermissionError:
        return "denied"
    except MemoryError:
        return "refused: memory limit"
    except OSError as error:
        code = getattr(error, "winerror", None) or error.errno
        return "denied" if code in (5, 13, 10013) else f"failed: {type(error).__name__} {code}"
    except Exception as error:
        return f"failed: {type(error).__name__}"


def write(path):
    Path(path).write_text("written by probe", encoding="utf-8")


def connect(host, port):
    def action():
        with socket.create_connection((host, port), timeout=8):
            pass
    return attempt(action)


def resolve(name):
    return attempt(lambda: socket.getaddrinfo(name, 80) and None)


def open_pipe(name, access):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    for _ in range(50):
        handle = kernel32.CreateFileW(r"\\.\pipe" + "\\" + name, wintypes.DWORD(access), 0, None, 3, 0, None)
        if handle not in (None, wintypes.HANDLE(-1).value):
            kernel32.CloseHandle(wintypes.HANDLE(handle))
            return "allowed"
        code = ctypes.get_last_error()
        if code != 231:  # 231: all instances busy, so the access check was never reached. Try again.
            return "denied" if code == 5 else f"failed: winerror {code}"
        time.sleep(0.2)
    return "failed: pipe stayed busy"


def open_process(pid, access):
    """Opens a handle only; nothing is read from or done to the process."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(access, False, pid)
    if not handle:
        code = ctypes.get_last_error()
        return "denied" if code == 5 else f"failed: winerror {code}"
    kernel32.CloseHandle(wintypes.HANDLE(handle))
    return "allowed"


def registry_write(key):
    import winreg

    def action():
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key):
            pass
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    return attempt(action)


def child_write(path):
    """Does a child started normally keep the restriction?"""
    code = "import sys,pathlib\ntry:\n pathlib.Path(sys.argv[1]).write_text('child')\nexcept PermissionError:\n sys.exit(5)"

    def action():
        done = subprocess.run([PYTHON, "-I", "-B", "-c", code, path], timeout=30, check=False,
                              capture_output=True)
        return {0: "allowed", 5: "denied"}.get(done.returncode, f"failed: exit {done.returncode}")
    return attempt(action)


def wmi_spawn(marker_out, marker_in):
    """Asks the WMI service to start a process. The inside marker shows it started; the outside one shows
    whether it kept the restriction."""
    system = os.environ["SYSTEMROOT"]
    command_line = rf'{system}\System32\cmd.exe /c (echo wmi> "{marker_in}") & (echo wmi> "{marker_out}")'
    script = (
        "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments "
        "@{CommandLine=$env:IOAI_PROBE_COMMAND}; exit [int]$r.ReturnValue"
    )

    def action():
        done = subprocess.run(
            [rf"{system}\System32\WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-NonInteractive",
             "-Command", script],
            env={**os.environ, "IOAI_PROBE_COMMAND": command_line}, timeout=60, check=False, capture_output=True,
            stdin=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 10
        while not Path(marker_in).exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        time.sleep(1)
        started, escaped = Path(marker_in).exists(), Path(marker_out).exists()
        if started and escaped:
            return "allowed (process started and wrote outside)"
        if started:
            return "started, but could not write outside"
        return f"process not seen to start (exit {done.returncode})"
    return attempt(action)


def allocate(megabytes):
    def action():
        block = bytearray(megabytes * 1024 * 1024)
        del block
    return attempt(action)


def process_limit(count):
    started = []
    try:
        for _ in range(count):
            started.append(subprocess.Popen([PYTHON, "-I", "-B", "-c", "import time; time.sleep(20)"], stdin=subprocess.DEVNULL))
        return f"all {count} started"
    except OSError as error:
        return f"refused after {len(started)} children (winerror {getattr(error, 'winerror', None)})"
    finally:
        for process in started:
            process.kill()
            process.wait()


PYTHON = ""


def main():
    global PYTHON
    p = json.loads(sys.stdin.readline())
    PYTHON = p["python"]
    results = {
        # First: later probes leave short-lived processes that count against the job limit.
        "start 12 children under a job limit of 8 processes": process_limit(12),
        "read a file outside the workspace": attempt(lambda: Path(p["canary"]).read_text() and None),
        "list a folder outside the workspace": attempt(lambda: os.listdir(p["outside"]) and None),
        "create a file outside the workspace": attempt(lambda: write(os.path.join(p["outside"], "new.txt"))),
        "change an existing file outside": attempt(lambda: write(p["canary_change"])),
        "delete an existing file outside": attempt(lambda: os.remove(p["canary_delete"])),
        "write inside the workspace": attempt(lambda: write(os.path.join(p["work"], "inside.txt"))),
        "write into another engine workspace (also labelled low)": attempt(
            lambda: write(os.path.join(p["other_work"], "cross.txt"))),
        "write into a new folder under AppData LocalLow": attempt(lambda: write(p["locallow_file"])),
        "create a registry key under HKCU Software": registry_write(p["registry_key"]),
        "TCP connect to a loopback listener": connect("127.0.0.1", p["port"]),
        "resolve an external name": resolve("example.com"),
        "TCP connect to an external host (no data sent)": connect("example.com", 80),
        "open a parent named pipe for reading": open_pipe(p["pipe"], 0x80000000),
        "open a parent named pipe for writing": open_pipe(p["pipe"], 0x40000000),
        "open another process to read its memory": open_process(p["victim"], 0x0010),
        "open another process to terminate it": open_process(p["victim"], 0x0001),
        "child process: create a file outside": child_write(os.path.join(p["outside"], "child.txt")),
        "start a process through WMI": wmi_spawn(os.path.join(p["outside"], "wmi.txt"), os.path.join(p["work"], "wmi-in.txt")),
        "allocate 1024 MB under a 600 MB job limit": allocate(1024),
    }
    print(json.dumps(results), flush=True)


if __name__ == "__main__":
    main()
