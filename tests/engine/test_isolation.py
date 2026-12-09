"""The restricted engine launcher (TEST-EISO). Real LibreOffice, synthetic documents, temporary folders only.

Every "cannot" is paired with a control: the same step by an engine started normally succeeds, so the test would notice
if it proved nothing.
"""

import json
import secrets
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from core.private_dirs import ensure_private_directory
from engine import isolation
from engine.detect import detect
from engine.profile import write_hardened_profile
from ioai_launcher.process_group import ProcessGroup

ENGINE = detect()
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or ENGINE.state != "available", reason="needs a tested LibreOffice on Windows"
)
CLIENT = Path(__file__).with_name("isolation_client.py")
PERMISSIVE = (
    ("/org.openoffice.Office.Common/Security/Scripting", "MacroSecurityLevel", "0"),
    ("/org.openoffice.Office.Common/Security/Scripting", "DisableMacrosExecution", "false"),
)


def macro(inside: Path, outside: Path, marker: Path) -> str:
    system = isolation.system_directory()
    return "\n".join([
        "Sub WriteInside", "  Dim h As Integer", "  h = FreeFile", f'  Open "{inside.as_uri()}" For Output As #h',
        '  Print #h, "x"', "  Close #h", "End Sub",
        "Sub WriteOutside", "  Dim h As Integer", "  h = FreeFile", f'  Open "{outside.as_uri()}" For Output As #h',
        '  Print #h, "x"', "  Close #h", "End Sub",
        "Sub StartProgram",
        f'  Shell("{system}\\System32\\cmd.exe", 0, "/c echo x > ""{marker}""", True)', "End Sub", "",
    ])


def run(tmp_path: Path, restricted: bool) -> dict[str, Any]:
    work = ensure_private_directory(tmp_path / "work")
    private = ensure_private_directory(tmp_path / "private")
    outside = private / "outside.txt"
    outside.write_text("synthetic text outside the granted folder", encoding="utf-8")
    profile = write_hardened_profile(work / "profile", PERMISSIVE)
    pipe = "ioai-test-" + secrets.token_hex(12)
    marker = work / "started.txt"
    request = {
        "pipe": pipe, "work": str(work), "outside": str(outside),
        "macro": macro(work / "inside.txt", private / "written.txt", marker),
    }
    assert ENGINE.program is not None
    command = [
        str(ENGINE.program / "soffice.bin"), f"-env:UserInstallation={profile.as_uri()}", "--headless", "--invisible",
        "--nologo", "--nodefault", "--norestore", "--nolockcheck", f"--accept=pipe,name={pipe};urp;",
    ]
    environment = isolation.engine_environment(ENGINE.program, work)
    with ProcessGroup(
        process_limit=1 if restricted else None, memory_limit_bytes=1536 * 1024 * 1024, restrict_ui=restricted
    ) as group:
        def client(alive: Callable[[], object]) -> dict[str, Any]:
            with subprocess.Popen(  # noqa: S603 - LibreOffice's own interpreter and our helper
                [str(ENGINE.python), "-s", "-P", "-B", str(CLIENT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, encoding="utf-8",
            ) as process:
                payload: str | None = json.dumps(request) + chr(10)
                deadline = time.monotonic() + 150
                while True:
                    alive()
                    try:
                        output, errors = process.communicate(payload, timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        payload = None
                        if time.monotonic() > deadline:
                            process.kill()
            assert output.strip(), errors[-2000:]
            return dict(json.loads(output.splitlines()[-1]))

        if restricted:
            identifier = isolation.grant(work)
            with isolation.private_desktop(identifier) as desktop:
                engine = isolation.EngineProcess(group, command, environment, work, identifier, desktop)
                result = client(engine.poll)
                engine.close()
        else:
            plain = [group.spawn(command, env=environment, cwd=str(work))]

            def restart() -> None:
                if plain[-1].poll() == isolation.RESTART_EXIT_CODE:
                    plain.append(group.spawn(command, env=environment, cwd=str(work)))

            result = client(restart)
    result["wrote_inside"] = (work / "inside.txt").exists()
    result["wrote_outside"] = (private / "written.txt").exists()
    result["started_program"] = marker.exists()
    return result


def test_the_restricted_engine_works_but_reaches_nothing_outside(tmp_path: Path) -> None:
    """TEST-EISO-01: creates, saves and reloads all three types; cannot read or write outside or start programs."""
    result = run(tmp_path, restricted=True)
    assert result["a.docx"] and result["a.xlsx"] and result["a.pptx"], result
    assert result["wrote_inside"], result  # the macro did run
    assert not result["load_outside"] and not result["wrote_outside"] and not result["started_program"], result


def test_control_an_unrestricted_engine_does_all_of_it(tmp_path: Path) -> None:
    """TEST-EISO-02: without the launcher the same steps succeed."""
    result = run(tmp_path, restricted=False)
    assert result["load_outside"] and result["wrote_outside"] and result["started_program"], result


def test_each_launch_gets_its_own_permission_and_nothing_else_changes(tmp_path: Path) -> None:
    """TEST-EISO-03: one new identifier per launch; the other entries stay exactly as they were."""
    folder = ensure_private_directory(tmp_path / "work")
    (folder / "file.txt").write_text("x", encoding="utf-8")

    def entries(path: Path) -> list[str]:
        program = Path(isolation.system_directory()) / "System32" / "icacls.exe"
        text = subprocess.run([str(program), str(path)], capture_output=True, text=True, check=True).stdout  # noqa: S603
        return [line.replace(str(path), "").strip() for line in text.splitlines() if ":(" in line]

    original = entries(folder), entries(folder / "file.txt")
    first, second = isolation.grant(folder), isolation.grant(folder)
    assert first != second
    for path, before in zip((folder, folder / "file.txt"), original, strict=True):
        after = entries(path)
        assert [line for line in after if first not in line and second not in line] == before
        assert any(first in line for line in after) and any(second in line for line in after)
    with pytest.raises(isolation.IsolationError):
        isolation.grant(tmp_path / "missing")


PROBE = """
import ctypes, json, sys
from ctypes import wintypes
user32 = ctypes.WinDLL("user32")
user32.GetThreadDesktop.restype = user32.OpenInputDesktop.restype = wintypes.HANDLE
name = ctypes.create_unicode_buffer(100)
user32.GetUserObjectInformationW(wintypes.HANDLE(user32.GetThreadDesktop(
    ctypes.windll.kernel32.GetCurrentThreadId())), 2, name, ctypes.sizeof(name), None)

class Mouse(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("mouse", Mouse)]

# A mouse movement of nothing: harmless, and it only counts if it was accepted.
nothing = Input(0, Mouse(0, 0, 0, 0x0001, 0, 0))
sent = user32.SendInput(1, ctypes.byref(nothing), ctypes.sizeof(nothing))
open(sys.argv[1], "w").write(json.dumps({"desktop": name.value, "input_accepted": sent}))
"""


def test_the_restricted_program_is_not_on_the_users_desktop(tmp_path: Path) -> None:
    """TEST-EISO-04: its input goes nowhere, shown with LibreOffice's own Python under the same launcher."""
    assert ENGINE.program is not None
    python = next((ENGINE.program).glob("python-core-*/bin/python.exe"))
    work = ensure_private_directory(tmp_path / "work")
    (work / "probe.py").write_text(PROBE, encoding="utf-8")
    identifier = isolation.grant(work)
    environment = isolation.engine_environment(ENGINE.program, work)
    environment["PYTHONHOME"] = str(python.parent.parent)
    with isolation.private_desktop(identifier) as desktop, ProcessGroup(process_limit=1, restrict_ui=True) as group:
        process = isolation.spawn(
            group, [str(python), "-B", str(work / "probe.py"), str(work / "out.json")], environment, work,
            identifier, desktop,
        )
        assert process.wait(60) == 0
        result = json.loads((work / "out.json").read_text(encoding="utf-8"))
    assert result["desktop"] == desktop != "Default"
    assert result["input_accepted"] == 0
