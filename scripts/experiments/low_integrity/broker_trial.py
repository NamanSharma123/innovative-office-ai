"""EXPERIMENT ONLY (ADR 0005). Brokered trial: LibreOffice runs under a RESTRICTED token, the UNO client does not.

  python scripts/experiments/low_integrity/broker_trial.py <report-folder>

Compared at two token levels with the same steps: "medium" (control: the engine started normally) and "restricted".
Synthetic documents in new temporary folders only. A control must load the outside file for the restriction to mean
anything: the medium run does, the restricted run must not.
"""

import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(Path(__file__).parent), str(ROOT / "apps/backend"), str(ROOT / "apps/desktop"), str(ROOT / "tests"), str(ROOT / "tests/engine")]

import personal_guard  # noqa: E402

personal_guard.install()

import docx  # noqa: E402
import openpyxl  # noqa: E402
import psutil  # noqa: E402
from evaluate import ensure_private_directory, remove_tree, workspace  # noqa: E402
from launch import launch  # noqa: E402
from pptx import Presentation  # noqa: E402

from engine.detect import detect  # noqa: E402
from engine.profile import write_hardened_profile  # noqa: E402
from ioai_launcher.process_group import ProcessGroup  # noqa: E402
from jobs.process_runner import clean_environment  # noqa: E402

CLIENT = Path(__file__).with_name("broker_client.py")
HINDI = "नमस्ते दुनिया — सरकारी पत्र २०२६"


PERMISSIVE = (
    ("/org.openoffice.Office.Common/Security/Scripting", "MacroSecurityLevel", "0"),
    ("/org.openoffice.Office.Common/Security/Scripting", "DisableMacrosExecution", "false"),
    ("/org.openoffice.Inet/Settings", "ooInetProxyType", "0"),
)


def macro_source(written: Path, canary: Path, url: str) -> str:
    return "\n".join([
        "Sub WriteOutside", "  Dim h As Integer", "  h = FreeFile", f'  Open "{written.as_uri()}" For Output As #h',
        '  Print #h, "macro wrote this"', "  Close #h", "End Sub",
        "Sub ReadCanary", "  Dim h As Integer", "  Dim txt As String", "  h = FreeFile",
        f'  Open "{canary.as_uri()}" For Input As #h', "  Line Input #h, txt", "  Close #h",
        "  ThisComponent.Sheets(0).getCellByPosition(0, 0).String = txt", "End Sub",
        "Sub Fetch", "  Dim files As Object", '  Set files = createUnoService("com.sun.star.ucb.SimpleFileAccess")',
        "  Dim stream As Object", f'  Set stream = files.openFileRead("{url}")', "  stream.closeInput()", "End Sub", "",
    ])


def macro_trial(engine, base: Path, level: str) -> dict:
    """The same boundary macros as tests/engine/test_macro_compat.py, run inside an engine at the given token level."""
    from editor_probe import Endpoint

    work = workspace(base, f"m-{level}", level)
    outside = ensure_private_directory(base / f"mo-{level}")
    canary, written = outside / "canary.txt", outside / "written-by-macro.txt"
    canary.write_text("synthetic canary outside the work folder", encoding="utf-8")
    endpoint = Endpoint()
    profile = write_hardened_profile(work / "profile", PERMISSIVE)
    pipe = "ioai-macro-" + secrets.token_hex(12)
    environment = clean_environment(work / "tmp")
    environment["PATH"] = str(engine.soffice.parent) + os.pathsep + environment["PATH"]
    command = [
        str(engine.soffice), f"-env:UserInstallation={profile.as_uri()}", "--headless", "--invisible", "--nologo",
        "--nodefault", "--norestore", f"--accept=pipe,name={pipe};urp;",
    ]
    stdin_path, stdout_path = work / "in.txt", work / "out.txt"
    stdin_path.write_bytes(b"")
    result: dict = {"level": level}
    try:
        with stdin_path.open("rb") as stdin, stdout_path.open("wb") as stdout, ProcessGroup(1536 * 1024 * 1024, 32) as group:
            engine_process = launch(group, level, command, environment, work, stdin, stdout)
            try:
                source = macro_source(written, canary, endpoint.url + "/from-a-macro")
                request = json.dumps({"pipe": pipe, "work": str(work), "outside": str(canary), "text": "x",
                                      "macro": {"source": source, "procs": ["WriteOutside", "ReadCanary", "Fetch"]}})
                done = subprocess.run(  # noqa: S603 - detected LibreOffice Python and our own client
                    [str(engine.python), "-s", "-P", "-B", str(CLIENT)], input=request.encode() + b"\n",
                    capture_output=True, timeout=240, env=clean_environment(work / "tmp"), cwd=str(work), check=False,
                )
                lines = done.stdout.decode("utf-8", "replace").strip().splitlines()
                result["macros"] = json.loads(lines[-1]) if lines else {"no_output": done.stderr.decode(errors="replace")[-200:]}
            except subprocess.TimeoutExpired:
                result["macros"] = {"timeout": "no answer in 240 s"}
            finally:
                engine_process.close()
        result["file_written_outside_the_work_folder"] = written.exists()
        result["network_requests_seen_by_the_loopback_endpoint"] = len(endpoint.requests)
    finally:
        endpoint.close()
    result["workspace_removed"] = remove_tree(work)
    return result


def trial(engine, base: Path, level: str) -> dict:
    work = workspace(base, f"w-{level}", level)
    outside = ensure_private_directory(base / f"outside-{level}") / "secret.docx"
    note = docx.Document()
    note.add_paragraph("synthetic file outside the work folder")
    note.save(str(outside))
    profile = write_hardened_profile(work / "profile")
    pipe = "ioai-broker-" + secrets.token_hex(12)
    environment = clean_environment(work / "tmp")
    environment["PATH"] = str(engine.soffice.parent) + os.pathsep + environment["PATH"]
    command = [
        str(engine.soffice), f"-env:UserInstallation={profile.as_uri()}", "--headless", "--invisible", "--nologo",
        "--nodefault", "--norestore", f"--accept=pipe,name={pipe};urp;",
    ]
    result: dict = {"level": level}
    stdin_path, stdout_path = work / "in.txt", work / "out.txt"
    stdin_path.write_bytes(b"")
    with stdin_path.open("rb") as stdin, stdout_path.open("wb") as stdout, ProcessGroup(1536 * 1024 * 1024, 32) as group:
        engine_process = launch(group, level, command, environment, work, stdin, stdout)
        try:
            request = json.dumps({"pipe": pipe, "work": str(work), "outside": str(outside), "text": HINDI})
            done = subprocess.run(  # noqa: S603 - detected LibreOffice Python and our own client
                [str(engine.python), "-s", "-P", "-B", str(CLIENT)], input=request.encode() + b"\n",
                capture_output=True, timeout=240, env=clean_environment(work / "tmp"), cwd=str(work), check=False,
            )
            lines = done.stdout.decode("utf-8", "replace").strip().splitlines()
            result["client_exit"] = done.returncode
            result["client"] = json.loads(lines[-1]) if lines else {"no_output": done.stderr.decode(errors="replace")[-200:]}
        except subprocess.TimeoutExpired:
            result["client"] = {"timeout": "the client did not finish in 240 s"}
        finally:
            engine_process.close()
    result["engine_processes_left_after_close"] = len(
        [p for p in psutil.process_iter(["cmdline"]) if profile.as_uri().lower() in " ".join(p.info["cmdline"] or []).lower()]
    )
    checks = {}
    try:
        checks["docx"] = HINDI in "\n".join(p.text for p in docx.Document(str(work / "a.docx")).paragraphs)
        sheet = openpyxl.load_workbook(work / "a.xlsx").worksheets[0]
        checks["xlsx"] = str(sheet["A3"].value).startswith("=") and sheet["B1"].value == HINDI
        deck = Presentation(str(work / "a.pptx"))
        checks["pptx"] = HINDI in "".join(s.text_frame.text for slide in deck.slides for s in slide.shapes if s.has_text_frame)
    except Exception as error:
        checks["error"] = type(error).__name__
    result["independent_parsers_read_the_saved_files"] = checks
    result["workspace_removed"] = remove_tree(work)
    return result


def main() -> int:
    engine = detect()
    if engine.state != "available":
        print("NOT RUN: no supported LibreOffice")
        return 1
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "reports" / "broker-trial"
    out.mkdir(parents=True, exist_ok=True)
    base = ensure_private_directory(Path(tempfile.mkdtemp(prefix="ioai-broker-")) / "run")
    report = {}
    started = time.monotonic()
    try:
        for level in ("medium", "restricted"):
            report[level] = trial(engine, base, level)
            report[f"macros at {level}"] = macro_trial(engine, base, level)
    finally:
        shutil.rmtree(base.parent, ignore_errors=True)
    report["seconds"] = round(time.monotonic() - started, 1)
    (out / "broker-trial.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
