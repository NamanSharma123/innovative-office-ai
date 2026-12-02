"""Cross-user check, OWNER side. Developer tool; never packaged. See docs/testing/cross-user-verification.md.

Creates a synthetic data folder under C:\\Users\\Public (so that only the application's own access lists
protect it), starts the real local service, a headless LibreOffice with its UNO pipe and the real editor on
a synthetic document, then waits while the probe runs as another user. It creates no account, handles no
password, changes no permission outside its own new folder and writes no token to disk.

  python prepare_owner.py              wait for the second user to run the probe
  python prepare_owner.py --self-test  run the probe as yourself (shows the probe can detect access)
"""

import ctypes
import hashlib
import json
import os
import platform
import secrets
import shutil
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "apps/backend"), str(ROOT / "apps/desktop"), str(ROOT / "tests/engine")]
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.desktop"
PROBE = Path(__file__).with_name("probe_other_user.ps1")
USERS_SID = "*S-1-5-32-545"
PRIVATE = ("db", "tmp", "backups", "logs", "editor-profiles")
MARKER = "synthetic private content"


def control_pipe(name: str) -> None:
    """A pipe anyone may read and write: the probe must reach it, or its pipe results mean nothing."""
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
        "\\\\.\\pipe\\" + name, 3, 0, 8, 4096, 4096, 0, ctypes.byref(attributes)
    )

    def serve() -> None:
        while True:
            kernel32.ConnectNamedPipe(handle, None)
            time.sleep(0.2)
            kernel32.DisconnectNamedPipe(handle)

    threading.Thread(target=serve, daemon=True).start()


def new_pipes(before: set[str], match: str) -> list[str]:
    return sorted(item for item in set(os.listdir("\\\\.\\pipe\\")) - before if match in item)  # noqa: PTH208


def token_leaks(token: str, data: Path) -> dict[str, object]:
    """Owner side: the launch token must not be in any file of the data folder or in any command line."""
    import psutil

    needles = (token.encode("ascii"), token.encode("utf-16-le"))
    found, unread, scanned = [], [], 0
    for path in data.rglob("*"):
        if not path.is_file():
            continue
        try:
            content = path.read_bytes()
        except OSError:
            unread.append(path.relative_to(data).as_posix())
            continue
        scanned += 1
        if any(needle in content for needle in needles):
            found.append(path.relative_to(data).as_posix())
    command_lines = sum(
        token in " ".join(process.info["cmdline"] or []) for process in psutil.process_iter(["cmdline"])
    )
    return {"files_scanned": scanned, "files_not_readable": unread, "files_containing_token": found,
            "command_lines_containing_token": command_lines}


def source_commit() -> str:
    git = shutil.which("git")
    if git is None:
        return "unknown (git not on PATH)"
    done = subprocess.run(  # noqa: S603 - fixed arguments
        [git, "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "unknown"


def main() -> int:
    self_test = "--self-test" in sys.argv
    if not self_test and ctypes.windll.shell32.IsUserAnAdmin():
        print("INVALID: run the owner side in a normal, non-elevated PowerShell")
        return 1
    import django

    django.setup()
    import docx
    from editor_probe import processes_under, stop_all, wait_for_window

    from engine import editor
    from engine.detect import detect
    from engine.editor import editor_environment, launch_editor
    from engine.profile import write_hardened_profile
    from ioai_launcher.app_dirs import data_directory
    from ioai_launcher.process_group import ProcessGroup
    from ioai_launcher.server import LocalServer

    engine = detect()
    if engine.state != "available":
        print("NOT RUN: no supported LibreOffice")
        return 1
    public = Path(os.environ.get("PUBLIC", r"C:\Users\Public"))
    shared = public / f"ioai-xuser-{secrets.token_hex(6)}"
    shared.mkdir()
    # Other accounts may read and run the probe but not change it (review L3). Only `results` is writable.
    owner_account = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
    subprocess.run(  # noqa: S603 - fixed arguments, our own new folder
        ["icacls.exe", str(shared), "/inheritance:r", "/grant:r", f"{owner_account}:(OI)(CI)F",  # noqa: S607
         "SYSTEM:(OI)(CI)F", f"{USERS_SID}:(OI)(CI)RX"], check=True, capture_output=True,
    )
    server = None
    editor_root = None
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
        probe_hash = hashlib.sha256((shared / PROBE.name).read_bytes()).hexdigest()
        data = shared / "data"
        server = LocalServer(data)
        session = server.start()
        for folder in PRIVATE:
            (data / folder / "synthetic-secret.txt").write_text(MARKER, encoding="utf-8")

        # A temporary document where the application keeps work in progress.
        job = data / "tmp" / "job-synthetic"
        job.mkdir()
        temporary_document = job / "synthetic-new.docx"
        editor_document = job / "synthetic-open-in-editor.docx"
        document = docx.Document()
        document.add_paragraph(MARKER)
        # Two files: the editor keeps its own open and locked, which would turn a probe result into a
        # sharing error instead of an allow or deny. The probe targets the unlocked one.
        document.save(str(temporary_document))
        document.save(str(editor_document))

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
        # The real editor, started the way the product starts it, on the synthetic document.
        editor_root = data / "editor-profiles"
        launch_editor(engine, editor_root, editor_document)
        if not wait_for_window(editor_root, editor_document.name):
            print("NOT RUN: the editor window did not appear")
            return 1
        deadline = time.monotonic() + 60
        while not new_pipes(before, uno) and time.monotonic() < deadline:
            time.sleep(0.2)
        time.sleep(3)
        uno_pipes = new_pipes(before, uno)
        instance_pipes = new_pipes(before, "SingleOfficeIPC")
        editor_profiles = [p for p in editor_root.iterdir() if p.is_dir()]
        editor_pids = [p.pid for p in processes_under(editor_root) if p.name().lower() == "soffice.bin"]
        # Without these the probe would silently check nothing.
        if not (uno_pipes and len(instance_pipes) >= 2 and editor_profiles and editor_pids):
            print(f"NOT RUN: expected pipes or processes are missing (uno={len(uno_pipes)}, "
                  f"instance={len(instance_pipes)}, profiles={len(editor_profiles)}, editor={len(editor_pids)})")
            return 1
        leaks = token_leaks(session.token, data)
        real_data = data_directory()
        manifest = {
            "owner": os.environ.get("USERNAME", ""),
            "control_file": str(shared / "control.txt"),
            "control_pipe": control,
            "private_folders": [str(data / n) for n in PRIVATE],
            "temporary_document": str(temporary_document),
            "engine_profile": str(profile),
            "editor_profile": str(editor_profiles[0]),
            # Names only are listed by the probe. Left empty in the self-test, which runs as the owner.
            "owner_profile": "" if self_test else os.environ["USERPROFILE"],
            "owner_app_data": str(real_data) if not self_test and real_data.exists() else "",
            "uno_pipes": uno_pipes,
            "instance_pipes": instance_pipes,
            "service_port": session.port,
            "service_pid": os.getpid(),
            "engine_pid": process.pid,
            "editor_pid": editor_pids[0],
            "results": str(results / "results.json"),
            "probe_sha256": probe_hash,
        }
        (shared / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        command = (
            f'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{shared / PROBE.name}" '
            f'-Manifest "{shared / "manifest.json"}"'
        )
        if hashlib.sha256((shared / PROBE.name).read_bytes()).hexdigest() != probe_hash:
            print("INVALID: the probe script was changed after it was copied")
            return 1
        if self_test:
            subprocess.run(command, check=False, timeout=180)  # noqa: S603 - our own fixed command
        else:
            print(f"\nThe probe's SHA-256 is {probe_hash}. The second user can check it with Get-FileHash.")
            print("\nOption A: switch user to the second standard account, open PowerShell and run:\n")
            print(f"  {command}\n")
            print("Option B: in a second PowerShell window here (replace SECONDUSER):\n")
            escaped = command.replace('"', '\\"')
            print(f'  runas /user:{os.environ.get("COMPUTERNAME", ".")}\\SECONDUSER "{escaped}"\n')
            print("Windows asks for that account's password; this script never sees it.")
            input("Press Enter here after the probe says it has finished... ")
        report = Path(manifest["results"])
        if not report.is_file():
            print("NOT RUN: no results file was written")
            return 1
        outcome = json.loads(report.read_text(encoding="utf-8-sig"))
        if hashlib.sha256((shared / PROBE.name).read_bytes()).hexdigest() != probe_hash:
            print("INVALID: the probe script was changed while it ran")
            return 1
        # A third account could write a results file; the owner of the file must be the account it names.
        file_owner = subprocess.run(  # noqa: S603 - fixed arguments, our own file
            ["powershell.exe", "-NoProfile", "-Command", "(Get-Acl -LiteralPath $args[0]).Owner", str(report)],  # noqa: S607
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        # Whether the targets were still alive when probed: a dead target proves nothing.
        alive = process.poll() is None and bool(processes_under(editor_root))
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        folder = ROOT / "reports" / "cross-user" / f"{stamp}-{'self-test' if self_test else 'second-user'}"
        folder.mkdir(parents=True)
        owner_side = {
            "utc": stamp, "owner": manifest["owner"], "owner_is_elevated": bool(ctypes.windll.shell32.IsUserAnAdmin()),
            "windows": platform.platform(), "libreoffice": engine.version, "source_commit": source_commit(),
            "targets_alive_at_end": alive, "token_leaks": leaks, "results_file_owner": file_owner,
            "probe_sha256": probe_hash,
        }
        (folder / "probe-results.json").write_text(json.dumps(outcome, indent=1), encoding="utf-8")
        (folder / "owner-side.json").write_text(json.dumps(owner_side, indent=1), encoding="utf-8")
        verdict, lines = evaluate(outcome, owner_side, self_test)
        (folder / "summary.txt").write_text("\n".join([*lines, verdict]) + "\n", encoding="utf-8")
        sums = [
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}" for path in sorted(folder.iterdir())
        ]
        (folder / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="ascii")
        print("\n".join([*lines, verdict]))
        print(f"evidence folder: {folder}")
        return 0 if verdict.endswith(("PASS", "SELF-TEST OK")) else 1
    finally:
        if editor_root is not None:
            stop_all(editor_root)
            for started, _ in editor._editors:
                started.wait(timeout=20)
        group.close()
        if server is not None:
            server.stop()
        time.sleep(1)
        shutil.rmtree(shared, ignore_errors=True)
        print(f"removed {shared}: {not shared.exists()}")


def evaluate(outcome: dict, owner_side: dict, self_test: bool) -> tuple[str, list[str]]:
    lines = [f"  {c['name']}: {c['result']}" for c in outcome["checks"]]
    lines.append(f"probe ran as: {outcome['user']}")
    leaks = owner_side["token_leaks"]
    lines.append(
        f"  token in data files: {len(leaks['files_containing_token'])} of {leaks['files_scanned']} scanned "
        f"({len(leaks['files_not_readable'])} not readable); in command lines: "
        f"{leaks['command_lines_containing_token']}"
    )
    results = {c["name"]: c["result"] for c in outcome["checks"]}
    controls = results.get("control: read public file") == "allowed" and results.get(
        "control: open open-to-all pipe for writing"
    ) == "allowed"
    if not controls:
        return "CROSS-USER RESULT: INVALID (a positive control failed, so denials prove nothing)", lines
    if not owner_side["targets_alive_at_end"]:
        return "CROSS-USER RESULT: INVALID (the engine or editor ended during the run)", lines
    leaked = bool(leaks["files_containing_token"] or leaks["command_lines_containing_token"])
    if self_test:
        # As the owner, everything that must be denied to others should be reachable.
        blind = [c["name"] for c in outcome["checks"] if c["required"] == "denied" and c["result"] != "allowed"]
        lines += [f"  probe cannot detect access: {name}" for name in blind]
        lines.append("This shows what the probe can detect. It is NOT the cross-user result.")
        return ("CROSS-USER RESULT: SELF-TEST INCOMPLETE" if blind or leaked
                else "CROSS-USER RESULT: NOT RUN - SELF-TEST OK"), lines
    if owner_side["results_file_owner"].lower() != outcome["user"].lower():
        return "CROSS-USER RESULT: INVALID (the results file was not written by the account it names)", lines
    if outcome["user"].split("\\")[-1].lower() == owner_side["owner"].lower():
        return "CROSS-USER RESULT: INVALID (the probe ran as the owner)", lines
    if outcome["elevated"] or outcome["administrator_member"] or owner_side["owner_is_elevated"]:
        return "CROSS-USER RESULT: INVALID (both accounts must be non-elevated standard users)", lines
    failed = [c for c in outcome["checks"] if c["required"] and c["result"] not in c["required"].split("|")]
    lines += [f"FAIL: {c['name']} -> {c['result']} (needed {c['required']})" for c in failed]
    if leaked:
        lines.append("FAIL: the launch token was found in a file or a command line")
    return ("CROSS-USER RESULT: FAIL" if failed or leaked else "CROSS-USER RESULT: PASS"), lines


if __name__ == "__main__":
    sys.exit(main())
