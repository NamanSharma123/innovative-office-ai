"""EXPERIMENT ONLY (ADR 0002): what does a low-integrity headless LibreOffice stop, and does it still work?

  python scripts/experiments/low_integrity/evaluate.py [report-folder]

Every restriction is measured twice: the normal-integrity control, then low integrity. Synthetic files in
new temporary folders only. Makes one DNS lookup and one empty TCP connection to example.com. Creates and
removes one HKCU test key and one LocalLow test folder. This does not make the engine a sandbox, and the
product does not use it.
"""

import ctypes
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(Path(__file__).parent), str(ROOT / "apps/backend"), str(ROOT / "apps/desktop"), str(ROOT / "tests")]

import personal_guard  # noqa: E402

personal_guard.install()

import docx  # noqa: E402
import openpyxl  # noqa: E402
import psutil  # noqa: E402
from launch import label_low, launch, logon_sid_text  # noqa: E402
from pptx import Presentation  # noqa: E402

from core.private_dirs import ensure_private_directory  # noqa: E402
from engine.adapter import EXTENSIONS, WORKER, check_package  # noqa: E402
from engine.detect import detect  # noqa: E402
from engine.profile import write_hardened_profile  # noqa: E402
from ioai_launcher.process_group import ProcessGroup  # noqa: E402
from jobs.process_runner import clean_environment  # noqa: E402

PROBE = Path(__file__).with_name("probe.py")
UNO_FIXTURE = ROOT / "tests/engine/uno_fixture.py"
HINDI = "नमस्ते दुनिया — सरकारी पत्र २०२६"
KINDS = {"writer": "writer", "sheets": "sheets", "slides": "slides"}
LEVELS = ("medium", "low", "restricted")


def pipe_server(name: str) -> None:
    """A pipe with the default access list and this (medium integrity) process's label."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
    kernel32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    kernel32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateNamedPipeW("\\\\.\\pipe\\" + name, 3, 0, 8, 4096, 4096, 0, None)

    def serve() -> None:
        while True:
            kernel32.ConnectNamedPipe(handle, None)
            time.sleep(0.2)
            kernel32.DisconnectNamedPipe(handle)

    threading.Thread(target=serve, daemon=True).start()


def run(
    level: str, command: list[str], work: Path, request: dict, seconds: float, memory: int, processes: int
) -> tuple[int | None, list[str]]:
    """One launch inside its own job. Returns the exit code (None: killed at the time limit) and output lines."""
    stdin_path, stdout_path = work / "stdin.json", work / "stdout.txt"
    stdin_path.write_bytes(json.dumps(request).encode() + b"\n")
    environment = clean_environment(work / "tmp")
    with stdin_path.open("rb") as stdin, stdout_path.open("wb") as stdout, ProcessGroup(memory, processes) as group:
        process = launch(group, level, command, environment, work, stdin, stdout)
        try:
            code = process.wait(seconds)
        finally:
            process.close()
    return code, stdout_path.read_text(encoding="utf-8", errors="replace").splitlines()


def remove_tree(folder: Path) -> bool:
    """LibreOffice lock files are hidden and read-only; a plain delete fails on them."""
    import stat

    def clear(function, path, _):  # type: ignore[no-untyped-def]
        Path(path).chmod(stat.S_IWRITE)
        function(path)

    shutil.rmtree(folder, onerror=clear)
    return not folder.exists()


def lock_files(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.glob(".~lock.*#"))


def workspace(base: Path, name: str, level: str) -> Path:
    work = ensure_private_directory(base / name)
    (work / "tmp").mkdir()
    if level == "low":
        label_low(work)
    if level == "restricted":
        # Only this folder is opened to the restricted process, through the logon-session SID it carries.
        subprocess.run(  # noqa: S603 - fixed program, our own new folder
            ["icacls.exe", str(work), "/grant", f"*{logon_sid_text()}:(OI)(CI)M"], check=True, capture_output=True  # noqa: S607
        )
    return work


def probe_boundaries(engine, base: Path, level: str) -> dict:
    work = workspace(base, f"probe-{level}", level)
    other = workspace(base, f"other-{level}", level)
    outside = ensure_private_directory(base / f"outside-{level}")
    for name in ("canary.txt", "change.txt", "delete.txt"):
        (outside / name).write_text("synthetic canary", encoding="utf-8")
    locallow = Path(os.environ["USERPROFILE"]) / "AppData" / "LocalLow" / f"ioai-probe-{secrets.token_hex(6)}"
    locallow.mkdir()
    listener = socket.create_server(("127.0.0.1", 0))
    pipe = "ioai-lowil-" + secrets.token_hex(12)
    pipe_server(pipe)
    victim = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(300)"])  # noqa: S603
    request = {
        "work": str(work), "other_work": str(other), "outside": str(outside), "canary": str(outside / "canary.txt"),
        "canary_change": str(outside / "change.txt"), "canary_delete": str(outside / "delete.txt"),
        "locallow_file": str(locallow / "probe.txt"), "registry_key": f"Software\\ioai-probe-{secrets.token_hex(6)}",
        "port": listener.getsockname()[1], "pipe": pipe, "victim": victim.pid,
        "python": str(engine.python),
    }
    try:
        code, lines = run(level, [str(engine.python), "-s", "-P", "-B", str(PROBE)], work, request, 240,
                          600 * 1024 * 1024, 8)
        if code != 0 or not lines:
            return {"error": f"probe did not finish (exit {code})", "output": lines[-5:]}
        return json.loads(lines[-1])
    finally:
        victim.kill()
        victim.wait()
        listener.close()
        shutil.rmtree(locallow, ignore_errors=True)


def engine_processes(marker: Path) -> list[int]:
    needle = marker.as_uri().lower()
    return [p.pid for p in psutil.process_iter(["cmdline"]) if needle in " ".join(p.info["cmdline"] or []).lower()]


def last_message(lines: list[str]) -> dict:
    for line in reversed(lines):
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if "result" in message or "error" in message:
            return message
    return {"error": "no reply"}


def independent_check(kind: str, path: Path) -> str:
    """A parser that is not LibreOffice reads the file, at normal integrity, in this process."""
    if kind == "writer":
        text = "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    elif kind == "sheets":
        sheet = openpyxl.load_workbook(path).worksheets[0]
        if not str(sheet["A3"].value).startswith("="):
            return "formula missing"
        text = str(sheet["B1"].value)
    else:
        deck = Presentation(str(path))
        text = "".join(s.text_frame.text for slide in deck.slides for s in slide.shapes if s.has_text_frame)
    return "ok" if HINDI in text else "text missing"


def functionality(engine, base: Path, level: str) -> dict:
    results = {}
    for kind in KINDS:
        work = workspace(base, f"{kind}-{level}", level)
        output = work / ("new" + EXTENSIONS[kind])
        entry: dict = {}
        # 1. The product's own worker creates and reopens a blank document.
        profile = write_hardened_profile(work / "profile")
        params = {"type": kind, "soffice": str(engine.soffice), "profile_url": profile.as_uri(),
                  "pipe": "ioai-lowil-" + secrets.token_hex(12), "output": str(output)}
        started = time.monotonic()
        code, lines = run(level, [str(engine.python), "-s", "-P", "-B", str(WORKER)], work, {"params": params}, 180,
                          1536 * 1024 * 1024, 16)
        entry["create_seconds"] = round(time.monotonic() - started, 2)
        reply = last_message(lines)
        entry["create"] = "ok" if code == 0 and "result" in reply else f"failed (exit {code}): {reply}"
        entry["lock file left after create"] = lock_files(work)
        if entry["create"] == "ok":
            check_package(output, kind)
            # A left-over lock makes the next load fail in a headless engine ("document in use").
            for lock in work.glob(".~lock.*#"):
                lock.chmod(0o600)
                lock.unlink()
            # 2. Edit with Hindi text (and a formula), save in place, reopen, reread.
            profile = write_hardened_profile(work / "profile-edit")
            params = {"action": "edit_save_reopen", "kind": kind, "text": HINDI, "path": str(output),
                      "soffice": str(engine.soffice), "profile_url": profile.as_uri(),
                      "pipe": "ioai-lowil-" + secrets.token_hex(12)}
            code, lines = run(level, [str(engine.python), "-s", "-P", "-B", str(UNO_FIXTURE)], work, {"params": params},
                              180, 1536 * 1024 * 1024, 16)
            reply = last_message(lines)
            good = code == 0 and reply.get("result", {}).get("text", "").find(HINDI) >= 0
            if kind == "sheets":
                good = good and reply["result"].get("value") == 35 and reply["result"].get("recalculated") == 91
            entry["edit, save, reopen"] = "ok" if good else f"failed (exit {code}): {reply}"
            entry["independent parser"] = independent_check(kind, output) if good else "NOT RUN"
        entry["temp folder inside workspace used"] = sorted(p.name for p in (work / "tmp").iterdir())[:5]
        entry["processes left"] = len(engine_processes(work))
        entry["lock file left after edit"] = lock_files(work)
        entry["workspace removed"] = remove_tree(work)
        results[kind] = entry
    return results


def termination(engine, base: Path, level: str) -> dict:
    """A running engine is ended by closing its job, as the supervisor does on timeout or cancel."""
    work = workspace(base, f"kill-{level}", level)
    profile = write_hardened_profile(work / "profile")
    command = [str(engine.soffice), f"-env:UserInstallation={profile.as_uri()}", "--headless", "--invisible",
               "--nologo", "--nodefault", "--norestore", f"--accept=pipe,name=ioai-lowil-{secrets.token_hex(12)};urp;"]
    with (work / "in").open("wb"):
        pass
    with (work / "in").open("rb") as stdin, (work / "out").open("wb") as stdout:
        group = ProcessGroup(1536 * 1024 * 1024, 16)
        try:
            process = launch(group, level, command, clean_environment(work / "tmp"), work, stdin, stdout)
            time.sleep(8)
            running = len(engine_processes(work))
            integrity = process_integrity(engine_processes(work))
            process.close()
        finally:
            clean = group.close()
    left = len(engine_processes(work))
    removed = remove_tree(work)
    return {"processes while running": running, "integrity of those processes": integrity,
            "job reported clean": clean, "processes after close": left, "workspace removed": removed}


def process_integrity(pids: list[int]) -> list[str]:
    """Reads each engine process's integrity level from its token: proof of what was really tested."""
    kernel32, advapi32 = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
    advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    names = {0x1000: "low", 0x2000: "medium", 0x3000: "high"}
    found = []
    for pid in pids:
        process = kernel32.OpenProcess(0x1000, False, pid)
        token = wintypes.HANDLE()
        if process and advapi32.OpenProcessToken(wintypes.HANDLE(process), 0x0008, ctypes.byref(token)):
            buffer, size = ctypes.create_string_buffer(256), wintypes.DWORD()
            if advapi32.GetTokenInformation(token, 25, buffer, 256, ctypes.byref(size)):
                sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
                level = advapi32.GetSidSubAuthority(sid, 0)[0]
                found.append(names.get(level, hex(level)))
            kernel32.CloseHandle(token)
        if process:
            kernel32.CloseHandle(wintypes.HANDLE(process))
    return found


def main() -> int:
    engine = detect()
    if engine.state != "available":
        print("NOT RUN: no supported LibreOffice")
        return 1
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "reports" / "low-integrity"
    folder.mkdir(parents=True, exist_ok=True)
    base = ensure_private_directory(Path(tempfile.mkdtemp(prefix="ioai-lowil-")) / "run")
    if "--stability" in sys.argv:
        # Repeats the edit/save/reopen step at low integrity to see how often the engine crashes.
        count = int(sys.argv[sys.argv.index("--stability") + 1])
        tally: dict[str, list[str]] = {kind: [] for kind in KINDS}
        try:
            for _ in range(count):
                for kind, entry in functionality(engine, base, "low").items():
                    tally[kind].append(str(entry["edit, save, reopen"])[:60])
        finally:
            shutil.rmtree(base.parent, ignore_errors=True)
        (folder / "stability.json").write_text(json.dumps(tally, indent=1), encoding="utf-8")
        for kind, outcomes in tally.items():
            print(kind, f"{outcomes.count('ok')}/{len(outcomes)} ok", sorted(set(outcomes) - {"ok"}))
        return 0
    report: dict = {"engine": engine.version, "boundaries": {}, "functionality": {}, "termination": {}}
    try:
        for level in LEVELS:
            report["boundaries"][level] = probe_boundaries(engine, base, level)
            report["functionality"][level] = functionality(engine, base, level)
            report["termination"][level] = termination(engine, base, level)
    finally:
        shutil.rmtree(base.parent, ignore_errors=True)
    report["temporary folder removed"] = not base.parent.exists()
    (folder / "results.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    medium, low = report["boundaries"]["medium"], report["boundaries"]["low"]
    print(f"{'probe':58}{'control (medium)':28}low")
    for name in medium:
        print(f"{name:58}{medium[name]!s:28}{low.get(name)}")
    print(json.dumps({k: report[k] for k in ("functionality", "termination")}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
