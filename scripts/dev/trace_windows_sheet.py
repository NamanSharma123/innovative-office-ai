"""Developer step for Windows: follows the office engine with the Windows debugger while it draws one worksheet.

    python scripts/dev/trace_windows_sheet.py <folder of fetch_office_engine_windows.py>

Every worksheet came out black except for one pixel. This prints the sizes the engine uses on the way: pixels to a
twip, the size of its drawing surface, the rectangles it fills and the areas it clips to. Names come from the symbols
that The Document Foundation publishes. Generated text only; uses the developer-only build of the editor.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps" / "backend"), str(ROOT / "apps" / "desktop")]

from engine import mac_documents as office  # noqa: E402
from engine import windows_bundle  # noqa: E402
from jobs import parser_boundary, windows_office  # noqa: E402

MINUTES = 6
LINES = 400
SKIA = "SkiaSalGraphicsImpl"
# Which function, and what to print there. Arguments: rcx (this), rdx, r8, r9, then the stack from rsp+28.
WATCHED = (
    ("ScGridWindow::PaintTile", '?? ScGlobal::nScreenPPTX; ?? ScGlobal::nScreenPPTY; be 20-26'),
    ("VirtualDevice::SetOutputSizePixelScaleOffsetAndLOKBuffer", "dd @rdx L4; be 20-26"),
    ("ScOutputData::DrawDocumentBackground", "dt ScOutputData @rcx mnScr* mnArrCount mbSolidBackground mnX1 mnX2"),
    ("WinSalVirtualDevice::SetSize", "r rcx,rdx,r8"),
    (f"{SKIA}::setClipRegion", "kc 7"),
    (f"{SKIA}::ResetClipRegion", "kc 7"),
    (f"{SKIA}::drawRect", "r rdx,r8,r9; dq @rsp+28 L1"),
    (f"{SKIA}::createSurface", "kc 7"),
    (f"{SKIA}::getBitmap", "r r8,r9; dq @rsp+28 L2"),
)


def commands() -> str:
    lines = [".lines -d", "sxd -c \"gn\" eh", "sxi ld"]
    for number, (name, shown) in enumerate(WATCHED):
        # The first three are always on. They switch on the others, so that starting the engine is not printed.
        place = number if number < 3 else number + 17
        for offset, module in ((0, "mergedlo"), (40, "sclo")):
            lines.append(f'bu{place + offset} {module}!{name} ".echo AT {name}; {shown}; gc"')
    lines += ["bd 20-26", "g", "qd"]
    return "\n".join(lines) + "\n"


def main() -> int:
    folder = Path(sys.argv[1]).resolve(strict=True)
    debugger = Path(os.environ["PROGRAMFILES(X86)"]) / "Windows Kits/10/Debuggers/x64/cdb.exe"
    if not debugger.is_file():
        print("NOT RUN: no debugger on this computer")
        return 1
    _, engine = windows_bundle.packaged(folder)
    places = ("https://dev-downloads.libreoffice.org/symstore/symbols", "https://msdl.microsoft.com/download/symbols")
    symbols = ";".join(f"srv*{Path(tempfile.gettempdir()) / 'symbols'}*{place}" for place in places)
    with (tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as raw,
          socket.create_server(("127.0.0.1", 0)) as server):
        root = Path(raw).resolve()
        job = root / "job"
        job.mkdir()
        (root / "canary").write_bytes(b"private")
        script = root / "watch.txt"
        script.write_text(commands(), encoding="ascii")
        office._source(job, "sheets", "Title\nReport", "plain")
        environment = parser_boundary.worker_environment(job)
        environment[windows_office.VARIABLE] = json.dumps([
            str(folder / "ioai-office-diagnosis.dll"), str(engine), str(job), str(server.getsockname()[1]), "1", "0",
            "plain"])
        log = root / "said.txt"
        with log.open("w", encoding="utf-8", errors="replace") as said:
            running = subprocess.Popen(  # noqa: S603 - the debugger of the Windows kit, on this project's own worker
                [str(debugger), "-o", "-y", symbols, "-cf", str(script),
                 *parser_boundary.worker_command("jobs.windows_office")],
                cwd=job, env=environment, stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT)
            try:
                running.wait(MINUTES * 60)
            except subprocess.TimeoutExpired:
                print(f"stopped after {MINUTES} minutes")
                running.kill()
                running.wait(20)
        lines = [line for line in log.read_text("utf-8", "replace").splitlines() if not line.startswith("ModLoad")]
        first = next((index for index, line in enumerate(lines) if line.startswith("AT ")), 0)
        print("\n".join(lines[:60]), "\n...\n", "\n".join(lines[first:first + LINES]), sep="", flush=True)
        return 0 if any(line.startswith("AT ScOutputData") for line in lines) else 1


if __name__ == "__main__":
    sys.exit(main())
