"""Cross-user check, OWNER side. Developer tool; never packaged. See docs/testing/cross-user-verification.md.

Creates a synthetic data folder under C:\\Users\\Public (so that only the application's own access lists
protect it), starts the real local service and a headless LibreOffice with its UNO pipe, and waits while
the probe runs as another user. It creates no account, handles no password and writes no token to disk.

  python prepare_owner.py              wait for another user to run the probe
  python prepare_owner.py --self-test  run the probe as yourself (shows the probe can detect access)
"""

import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "apps/backend"), str(ROOT / "apps/desktop")]
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
PROBE = Path(__file__).with_name("probe_other_user.ps1")
USERS_SID = "*S-1-5-32-545"


def control_pipe(name: str) -> None:
    """A pipe anyone may read and write: the probe must reach it, or its pipe results mean nothing."""
    import ctypes
    from ctypes import wintypes

    class Attributes(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("descriptor", ctypes.c_void_p), ("inherit", wintypes.BOOL)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
    kernel32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    kernel32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
    descriptor = ctypes.c_void_p()
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        "D:(A;;GA;;;WD)", 1, ctypes.byref(descriptor), None
    )
    attributes = Attributes(ctypes.sizeof(Attributes), descriptor, False)
    handle = kernel32.CreateNamedPipeW(
        "\\\\.\\pipe\\" + name, 3, 0, 4, 4096, 4096, 0, ctypes.byref(attributes)
    )

    def serve() -> None:
        while True:
            kernel32.ConnectNamedPipe(handle, None)
            time.sleep(0.5)
            kernel32.DisconnectNamedPipe(handle)

    threading.Thread(target=serve, daemon=True).start()


def new_pipes(before: set[str], match: str) -> list[str]:
    return sorted(item for item in set(os.listdir("\\\\.\\pipe\\")) - before if match in item)  # noqa: PTH208


def main() -> int:
    self_test = "--self-test" in sys.argv
    import django

    django.setup()
    from engine.detect import detect
    from engine.editor import editor_environment
    from engine.profile import write_hardened_profile
    from ioai_launcher.process_group import ProcessGroup
    from ioai_launcher.server import LocalServer

    engine = detect()
    if engine.state != "available":
        print("NOT RUN: no supported LibreOffice")
        return 1
    public = Path(os.environ.get("PUBLIC", r"C:\Users\Public"))
    shared = public / f"ioai-xuser-{secrets.token_hex(6)}"
    shared.mkdir()
    server = None
    group = ProcessGroup()
    try:
        (shared / "control.txt").write_text("readable by every user", encoding="utf-8")
        results = shared / "results"
        results.mkdir()
        subprocess.run(  # noqa: S603 - fixed arguments, our own new folder
            ["icacls.exe", str(results), "/grant", f"{USERS_SID}:(OI)(CI)M"], check=True,  # noqa: S607
            capture_output=True,
        )
        shutil.copy(PROBE, shared / PROBE.name)
        data = shared / "data"
        server = LocalServer(data)
        session = server.start()
        for folder in ("db", "tmp", "backups", "logs", "editor-profiles"):
            (data / folder / "synthetic-secret.txt").write_text("synthetic private content", encoding="utf-8")
        profile = write_hardened_profile(data / "tmp" / "engine-profile")
        control = "ioai-xuser-control-" + secrets.token_hex(6)
        control_pipe(control)
        uno = "ioai-xuser-uno-" + secrets.token_hex(12)
        before = set(os.listdir("\\\\.\\pipe\\"))  # noqa: PTH208
        process = group.spawn(
            [str(engine.soffice), f"-env:UserInstallation={profile.as_uri()}", "--headless", "--invisible",
             "--nologo", "--nodefault", "--norestore", f"--accept=pipe,name={uno};urp;"],
            env=editor_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 60
        while not new_pipes(before, uno) and time.monotonic() < deadline:
            time.sleep(0.2)
        time.sleep(2)
        manifest = {
            "owner": os.environ.get("USERNAME", ""),
            "control_file": str(shared / "control.txt"),
            "control_pipe": control,
            "private_folders": [str(data / n) for n in ("db", "tmp", "backups", "logs", "editor-profiles")],
            "engine_profile": str(profile),
            "uno_pipes": new_pipes(before, uno),
            "instance_pipes": new_pipes(before, "SingleOfficeIPC"),
            "service_port": session.port,
            "service_pid": os.getpid(),
            "engine_pid": process.pid,
            "results": str(results / "results.json"),
        }
        (shared / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        command = (
            f'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{shared / PROBE.name}" '
            f'-Manifest "{shared / "manifest.json"}"'
        )
        if self_test:
            subprocess.run(command, check=False, timeout=120)  # noqa: S603 - our own fixed command
        else:
            print("\nSign in as OfficeAITest, or in a second PowerShell window run:\n")
            account = os.environ.get("COMPUTERNAME", ".") + "\\OfficeAITest"
            escaped = command.replace('"', '\\"')
            print(f'  runas /user:{account} "{escaped}"\n')
            print("Windows asks for that account's password; this script never sees it.")
            input("Press Enter here after the probe says it has finished... ")
        report = Path(manifest["results"])
        if not report.is_file():
            print("NOT RUN: no results file was written")
            return 1
        outcome = json.loads(report.read_text(encoding="utf-8-sig"))
        target = ROOT / "reports" / f"cross-user-{'self-test' if self_test else 'OfficeAITest'}.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(outcome, indent=1), encoding="utf-8")
        return evaluate(outcome, self_test, manifest["owner"], target)
    finally:
        group.close()
        if server is not None:
            server.stop()
        time.sleep(1)
        shutil.rmtree(shared, ignore_errors=True)
        print(f"removed {shared}: {not shared.exists()}")


def evaluate(outcome: dict, self_test: bool, owner: str, target: Path) -> int:
    for check in outcome["checks"]:
        print(f"  {check['name']}: {check['result']}")
    print(f"probe ran as: {outcome['user']}   evidence: {target}")
    results = {check["name"]: check["result"] for check in outcome["checks"]}
    controls = results.get("control: read public file") == "allowed" and results.get(
        "control: open open-to-all pipe for writing"
    ) == "allowed"
    if not controls:
        print("INVALID: a positive control failed, so denials prove nothing")
        return 1
    if self_test:
        print("SELF-TEST ONLY: shows the probe detects access. This is NOT the cross-user result.")
        return 0
    if outcome["user"].split("\\")[-1].lower() == owner.lower() or outcome["elevated"]:
        print("INVALID: the probe must run as a different, non-elevated standard user")
        return 1
    failed = [c for c in outcome["checks"] if c["required"] and c["result"] not in c["required"].split("|")]
    for check in failed:
        print(f"FAIL: {check['name']} -> {check['result']} (needed {check['required']})")
    print("CROSS-USER RESULT:", "FAIL" if failed else "PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
