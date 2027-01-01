"""Developer step for Windows: starts the office engine once for each kind, closed in and, to compare, open.

    python scripts/dev/diagnose_windows_office.py <folder of fetch_office_engine_windows.py> [<folder for pictures>]

Generated text only. Ends with 0 only if all three kinds drew a page and exported a PDF with all walls up.
Codes: 2 to 12 come from macos_office.cpp, 14 is its deadline, 15 to 18 mean that the work could not be moved to the
engine's own thread, 41 to 48 name an open wall, 30 the library itself.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps" / "backend"), str(ROOT / "apps" / "desktop"), str(ROOT / "scripts" / "dev")]

import fetch_office_engine_windows  # noqa: E402
from PIL import Image  # noqa: E402

from engine import linux_bundle, mac_bundle, windows_bundle  # noqa: E402
from engine import mac_documents as office  # noqa: E402
from jobs import appcontainer, parser_boundary, windows_office  # noqa: E402

HEIGHTS = (1230, 720, 540)


def stacks(process: int) -> str:
    """Where every thread of a stuck engine waits, with the names that The Document Foundation publishes."""
    debugger = Path(os.environ["PROGRAMFILES(X86)"]) / "Windows Kits/10/Debuggers/x64/cdb.exe"
    if not debugger.is_file():
        return "no debugger on this computer"
    symbols = Path(tempfile.gettempdir()) / "symbols"
    places = ("https://dev-downloads.libreoffice.org/symstore/symbols", "https://msdl.microsoft.com/download/symbols")
    path = ";".join(f"srv*{symbols}*{place}" for place in places)
    try:
        return subprocess.run(  # noqa: S603 - the debugger of the Windows kit, on this script's own process
            [str(debugger), "-pv", "-p", str(process), "-y", path, "-c", "~*kc 45; qd"], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, errors="replace", timeout=240, check=False).stdout[-60000:]
    except (OSError, subprocess.SubprocessError) as error:
        return f"no stacks: {type(error).__name__}"


def attempt(way: str, folder: Path, index: int, pictures: Path | None, profile: Path | None = None,
            keep: Path | None = None) -> bool:
    kind = office.KINDS[index]
    helper, engine = windows_bundle.packaged(folder)
    with (tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as raw,
          socket.create_server(("127.0.0.1", 0)) as server):
        root = Path(raw).resolve()
        (root / "canary").write_bytes(b"private")
        job = root / "job"
        job.mkdir()
        if profile:
            shutil.copytree(profile, job / "profile")
        office._source(job, kind, "Title\nReport\nहिन्दी", "plain")
        arguments = [str(helper), str(engine), str(job), str(server.getsockname()[1]), str(index), "0", "pdf"]
        started, said = time.monotonic(), ""
        try:
            if way == "open":
                arguments[0] = str(folder / "ioai-office-diagnosis.dll")
                environment = parser_boundary.worker_environment(job)
                environment[windows_office.VARIABLE] = json.dumps(arguments)
                done = subprocess.Popen(  # noqa: S603 - this project's own worker
                    parser_boundary.worker_command("jobs.windows_office"), cwd=job, env=environment,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                    errors="replace")
                try:
                    done.wait(20)
                except subprocess.TimeoutExpired:
                    print(stacks(done.pid), flush=True)
                said = done.communicate(timeout=60)[0][-1500:]
                code: object = done.returncode
            else:
                running = windows_office.Engine(arguments, job, restrict_ui=way == "closed")
                try:
                    code = running.wait(50)
                except subprocess.TimeoutExpired:
                    running.kill()
                    code = f"no end, {running.wait(20)}"
                running.stdin.close()
                running.stdout.close()
        except (OSError, subprocess.SubprocessError) as error:
            code = f"{type(error).__name__}: {error} / {error.__cause__}"
        files = sorted(path.name for path in job.iterdir())
        print(f"{way} {kind}: code {code}, {time.monotonic() - started:.1f} s, {files}", said, flush=True)
        if keep:
            shutil.copytree(job / "profile", keep)
        page = job / "page.raw"
        if pictures and page.is_file():
            Image.frombytes("RGBA", (960, HEIGHTS[index]), page.read_bytes(), "raw", "BGRA").save(
                pictures / f"{way}-{kind}.png")
        return code == 0 and {"page.raw", "output.pdf"} <= set(files)


def timed(name: str, work: Callable[[], object], times: int = 3) -> None:
    """Every value, in order: the first one often finds the files not read yet."""
    spent = []
    for _ in range(times):
        begun = time.monotonic()
        work()
        spent.append(round((time.monotonic() - begun) * 1000))
    print(f"TIME {name}: {spent} ms", flush=True)


def costs(folder: Path) -> None:
    """What opening a document spends outside the engine, and whether a profile that exists already makes it faster."""
    _, engine = windows_bundle.packaged(folder)
    timed("every file of the engine read", lambda: windows_bundle.verify_engine(engine), 2)
    timed("names and times of the engine's files", lambda: mac_bundle._fingerprint(engine))

    def worker() -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as raw:
            job = Path(raw).resolve() / "job"
            job.mkdir()
            running = windows_office.Engine([], job)  # no work for it: it starts, and ends with an error
            running.wait(50)
            running.stdin.close()
            running.stdout.close()

    def container() -> None:
        with (tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as raw, appcontainer.container() as identity):
            appcontainer.grant(Path(raw), identity.sid_text, "(M)")
            appcontainer.revoke(Path(raw), identity.sid_text)

    timed("a container with the rights to its folder, and its end", container)
    timed("the same with a worker that has nothing to do", worker)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as raw:
        kept = Path(raw) / "kept"
        for way in ("open", "closed"):
            attempt(way, folder, 0, None, keep=None if kept.exists() else kept)
            print("^ new profile; the next one has a profile from an earlier start", flush=True)
            attempt(way, folder, 0, None, profile=kept)


def smaller(folder: Path, pictures: Path | None) -> bool:
    """The engine without other languages: its size and checksum, and whether it still draws and exports all kinds."""
    target = folder / "smaller"
    if pictures:
        pictures.mkdir(parents=True, exist_ok=True)
    full, less = folder / windows_bundle.ENGINE, target / windows_bundle.ENGINE
    fetch_office_engine_windows.copy_smaller(full, less)
    for name in (windows_bundle.HELPER, "ioai-office-diagnosis.dll"):
        shutil.copy2(folder / name, target / name)
    for engine in (full, less):
        size = sum(path.stat().st_size for path in engine.rglob("*") if path.is_file()) // 1024 ** 2
        print(f"SMALLER {engine}: {size} MB, {linux_bundle.identity(engine)}", flush=True)
    good = [attempt(way, target, index, pictures) for way in ("open", "closed") for index in range(3)]
    print("SMALLER draws and exports:", good, flush=True)
    return all(good[3:])


def main() -> int:
    folder = Path(sys.argv[1]).resolve(strict=True)
    pictures = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
    if pictures:
        pictures.mkdir(parents=True, exist_ok=True)
    _, sid = appcontainer.runtime_capability()
    appcontainer.grant(folder, sid, "(RX)")
    passed = {way: [attempt(way, folder, index, pictures) for index in range(3)]
              for way in ("open", "windows-allowed", "closed")}
    print(passed, os.cpu_count(), "processors")
    costs(folder)
    works = smaller(folder, pictures / "smaller" if pictures else None)
    return 0 if all(passed["closed"]) and works else 1


if __name__ == "__main__":
    sys.exit(main())
