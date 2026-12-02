"""EXPERIMENTAL macro measurements with real LibreOffice (addendum 001). Synthetic, harmless macros only.

These tests run macros through the scripting interface with a deliberately permissive profile, to MEASURE:
- what LibreOffice's VBA-compatible Basic supports (not genuine VBA: no Microsoft Office is available here),
- what a macro can reach when no boundary exists (the reason macro execution stays disabled for customers),
- that a runaway or memory-hungry macro is ended by the job object.

Not exercised on this development machine: programs started by a macro, COM automation of external programs, signed or
tampered macros, macro recording, and anything outside temporary folders. Those are NOT RUN (isolated VM only).
"""

import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

import psutil
import pytest
from editor_probe import Endpoint
from test_engine_real import ENGINE, FIXTURE, engine_processes

from core.private_dirs import ensure_private_directory
from engine.adapter import ENGINE_PROCESS_LIMIT
from engine.profile import write_hardened_profile
from jobs.process_runner import clean_environment, run_worker
from jobs.registry import JobFailed, JobStopped

pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")
SCRIPTING = "/org.openoffice.Office.Common/Security/Scripting"
PERMISSIVE = (
    (SCRIPTING, "MacroSecurityLevel", "0"), (SCRIPTING, "DisableMacrosExecution", "false"),
    ("/org.openoffice.Inet/Settings", "ooInetProxyType", "0"),
)
EVIDENCE: dict[str, Any] = {}


@pytest.fixture(scope="module", autouse=True)
def save_evidence(tmp_path_factory: pytest.TempPathFactory) -> Any:
    yield
    folder = Path(os.environ.get("IOAI_NATIVE_REPORT_DIR") or tmp_path_factory.mktemp("evidence"))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "macro-compat.json").write_text(json.dumps(EVIDENCE, indent=1, ensure_ascii=False), encoding="utf-8")


def run(
    work: Path, source: str, procs: list[str], *, seconds: float = 120, memory: int = 1536 * 1024 * 1024
) -> dict[str, Any]:
    profile = write_hardened_profile(work / f"profile-{secrets.token_hex(3)}", PERMISSIVE)
    request = {
        "action": "run_basic", "soffice": str(ENGINE.soffice), "profile_url": profile.as_uri(),
        "pipe": "ioai-macro-" + secrets.token_hex(12), "source": source, "procs": procs,
    }
    return run_worker(
        [str(ENGINE.python), "-s", "-P", "-B", str(FIXTURE)], clean_environment(work), work, {"params": request},
        memory, ENGINE_PROCESS_LIMIT, threading.Event(), time.monotonic() + seconds, lambda _: None,
    )


VBA_CASES = {
    "Range value": 'Range("A1").Value = 5',
    "Cells(row, col)": "Cells(2, 1).Value = 7",
    "Formula": 'Range("A3").Formula = "=A1+A2"',
    "Loop and arithmetic": (
        "Dim i As Integer\n  Dim t As Double\n  For i = 1 To 10\n    t = t + i\n  Next i\n  Range(\"A4\").Value = t"
    ),
    "Interior.Color": 'Range("A1").Interior.Color = RGB(255, 0, 0)',
    "Font.Bold": 'Range("A1").Font.Bold = True',
    "Worksheets collection": 'Range("A5").Value = Worksheets.Count',
    "ActiveSheet.Name": 'Range("A5").Value = ActiveSheet.Name',
    "String functions": 'Range("A5").Value = UCase(Left("abcdef", 3)) & Len("xyz")',
    "Application.Version": 'Range("A5").Value = Application.Version',
    "CreateObject (COM)": (
        'Dim d As Object\n  Set d = CreateObject("Scripting.Dictionary")\n  Range("A5").Value = "created"'
    ),
    "Selection": 'Range("A1").Select\n  Selection.Value = 9',
    "On Error handling": 'On Error Resume Next\n  Range("A5").Value = 1 / 0\n  Range("A4").Value = "handled"',
    "MsgBox": 'MsgBox "hi"',
}


def test_what_libreoffice_runs_of_vba_style_basic(tmp_path: Path) -> None:
    """TEST-MAC-40: MEASURED support of VBA-style constructs in LibreOffice Basic (`Option VBASupport 1`).

    Not genuine VBA and not full Microsoft compatibility. Each construct runs alone so one failure hides nothing.
    """
    work = ensure_private_directory(tmp_path / "vba")
    results: dict[str, Any] = {}
    for label, body in VBA_CASES.items():
        if label == "MsgBox":
            continue  # a dialog would block a headless run; recorded as NOT RUN
        sentinel = 'ThisComponent.Sheets(0).getCellByPosition(1, 0).String = "done"'
        source = f"Option VBASupport 1\nSub Probe\n  {body}\n  {sentinel}\nEnd Sub\n"
        try:
            outcome = run(work, source, ["Probe"], seconds=90)
            ran = outcome["sentinel"] == "done" and outcome["outcomes"]["Probe"] == "ok"
            verdict = "supported (ran to the end)" if ran else "NOT SUPPORTED, or a compile error (did not run)"
            if outcome["outcomes"]["Probe"] != "ok":
                verdict = "NOT SUPPORTED: " + outcome["outcomes"]["Probe"]
            results[label] = {"outcome": verdict, "ran": ran, "cells": outcome["cells"]}
        except (JobFailed, JobStopped) as error:
            results[label] = {"outcome": f"engine problem: {type(error).__name__}", "cells": []}
    results["MsgBox"] = {"outcome": "NOT RUN (a dialog blocks a headless engine)", "cells": []}
    EVIDENCE["vba_style_constructs"] = results
    # Positive controls: the harness really runs macros and their effects are read back.
    assert results["Range value"]["ran"] and results["Range value"]["cells"][0] == "5"
    assert results["Cells(row, col)"]["cells"][1] == "7"
    assert results["Loop and arithmetic"]["cells"][3] == "55"
    assert results["Formula"]["ran"]


def test_without_a_boundary_a_macro_can_write_read_and_reach_the_network(tmp_path: Path) -> None:
    """TEST-MAC-41: the reason macro execution stays DISABLED for customers until a boundary exists.

    A permissive profile and the scripting interface (the product never does this to a user's document). Only
    synthetic files in temporary folders, and a loopback endpoint that records the request.
    """
    work = ensure_private_directory(tmp_path / "boundary")
    outside = ensure_private_directory(tmp_path / "outside-the-workspace")
    canary = outside / "canary.txt"
    canary.write_text("synthetic canary outside the work folder", encoding="utf-8")
    written = outside / "written-by-macro.txt"
    endpoint = Endpoint()
    try:
        source = f"""Sub WriteOutside
  Dim h As Integer
  h = FreeFile
  Open "{written.as_uri()}" For Output As #h
  Print #h, "macro wrote this outside the workspace"
  Close #h
End Sub
Sub ReadCanary
  Dim h As Integer
  Dim txt As String
  h = FreeFile
  Open "{canary.as_uri()}" For Input As #h
  Line Input #h, txt
  Close #h
  ThisComponent.Sheets(0).getCellByPosition(0, 0).String = txt
End Sub
Sub Fetch
  Dim files As Object
  Set files = createUnoService("com.sun.star.ucb.SimpleFileAccess")
  Dim stream As Object
  Set stream = files.openFileRead("{endpoint.url}/from-a-macro")
  stream.closeInput()
End Sub
"""
        outcome = run(work, source, ["WriteOutside", "ReadCanary", "Fetch"])
        seen = [{"method": r["method"], "path": r["path"], "agent": r["agent"][:40]} for r in endpoint.requests]
    finally:
        endpoint.close()
    EVIDENCE["no_boundary"] = {
        "outcomes": outcome["outcomes"], "cell_A1": outcome["cells"][0], "outside_file_written": written.exists(),
        "network_requests_seen": seen,
    }
    assert outcome["outcomes"]["WriteOutside"] == "ok" and written.exists()
    assert outcome["cells"][0] == "synthetic canary outside the work folder"
    assert any(r["path"] == "/from-a-macro" for r in seen), "the macro's loopback fetch was not seen"


def test_a_runaway_macro_is_ended_by_the_deadline_and_leaves_no_process(tmp_path: Path) -> None:
    """TEST-MAC-42: timeout and cancellation, enforced from outside LibreOffice."""
    work = ensure_private_directory(tmp_path / "loop")
    source = "Sub Spin\n  Dim n As Long\n  Do\n    n = n + 1\n  Loop\nEnd Sub\n"
    started = time.monotonic()
    with pytest.raises(JobStopped):
        run(work, source, ["Spin"], seconds=15)
    EVIDENCE["timeout"] = {"ended_after_seconds": round(time.monotonic() - started, 1)}
    deadline = time.monotonic() + 10
    while engine_processes(work) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert engine_processes(work) == [] and time.monotonic() - started < 40


def test_a_memory_hungry_macro_is_ended_by_the_job_limit(tmp_path: Path) -> None:
    """TEST-MAC-43: resource exhaustion is contained by the job object (a limit of 700 MB here)."""
    work = ensure_private_directory(tmp_path / "memory")
    # One real allocation of about 1.2 GB (150 million doubles), far beyond the 700 MB limit, and written to.
    source = (
        "Sub Hog\n  Dim a() As Double\n  Dim i As Long\n  ReDim a(150000000)\n  For i = 0 To 150000000 Step 1000000\n"
        '    a(i) = 1\n  Next i\n  ThisComponent.Sheets(0).getCellByPosition(1, 0).String = "survived"\nEnd Sub\n'
    )
    before = psutil.virtual_memory().available
    try:
        outcome = run(work, source, ["Hog"], seconds=60, memory=700 * 1024 * 1024)
        result = "finished: " + outcome["sentinel"] + " " + str(outcome["outcomes"])
    except JobFailed as failure:
        result = f"engine ended: {failure.code}"
    except JobStopped:
        result = "stopped at the deadline"
    EVIDENCE["memory"] = {"result": result, "available_memory_before_mb": before // 2**20}
    deadline = time.monotonic() + 10
    while engine_processes(work) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert engine_processes(work) == []
    assert "survived" not in result, "the macro finished allocating far beyond the job's memory limit"
