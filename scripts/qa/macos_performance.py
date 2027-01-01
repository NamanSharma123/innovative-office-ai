"""Performance of the packaged Mac application on this machine. Needs IOAI_TEST_BUNDLE; synthetic data only.

startup [n]   warm launches (default 20): process start to the first answer the dashboard received, from the app's log
cold [n]      the same (default 8) after the files of the application were dropped from the file cache; the share that
              stayed is printed. System libraries stay cached, so a restart of the Mac can be slower.
first [n]     the same (default 2) from a fresh APFS clone: files that macOS has never checked, as after installing
idle          processor, power and memory of the application and its WebKit processes when nobody touches it
documents     open, edit and save long documents in the real engine
disk          size of the application and of a new data folder
"""

import ctypes
import io
import json
import mmap
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import psutil

BUNDLE = Path(os.environ["IOAI_TEST_BUNDLE"]).resolve(strict=True)
LOG = Path.home() / "Library/Logs/InnovativeOfficeAI/app.log"


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, -(-int(fraction * 100) * len(ordered) // 100) - 1)]


def show(name: str, values: list[float], unit: str = "ms") -> None:
    print(f"{name}: n={len(values)} p50={statistics.median(values):.0f} p95={percentile(values, 0.95):.0f} "
          f"max={max(values):.0f} {unit}", flush=True)


def webkit() -> set[int]:
    return {p.pid for p in psutil.process_iter(["name", "uids"])
            if "webkit" in (p.info["name"] or "").lower() and p.info["uids"] and p.info["uids"].real == os.getuid()}


def ready_since(position: int) -> float | None:
    """The time the application noted for the launch that followed this place in its log."""
    if LOG.stat().st_size < position:  # the log was rotated
        position = 0
    with LOG.open("rb") as handle:
        handle.seek(position)
        for line in handle:
            if b'"dashboard_ready"' in line:
                return float(json.loads(line)["duration_ms"])
    return None


def launch(app: Path, data: Path) -> tuple[subprocess.Popen[bytes], float, float]:
    program = app / "Contents/MacOS" / BUNDLE.stem
    position = LOG.stat().st_size if LOG.exists() else 0
    started = time.monotonic()
    process = subprocess.Popen([str(program), "--data-dir", str(data)],  # noqa: S603 - the application under test
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while time.monotonic() - started < 60:
        found = ready_since(position)
        if found is not None:
            return process, found, (time.monotonic() - started) * 1000
        if process.poll() is not None:
            raise SystemExit(f"The application ended with code {process.returncode}")
        time.sleep(0.03)
    process.kill()
    raise SystemExit("The dashboard was not ready within 60 seconds")


def stop(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def drop_from_cache(app: Path) -> float:
    """Asks macOS to forget the cached pages of the application. Returns the share that is still in memory."""
    library = ctypes.CDLL(None, use_errno=True)
    library.mmap.restype = ctypes.c_void_p
    library.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             ctypes.c_longlong]
    for call in (library.msync, library.mincore, library.munmap):
        call.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p][: 2 if call is library.munmap else 3]
    pages = stayed = 0
    for item in app.rglob("*"):
        if item.is_symlink() or not item.is_file() or not item.stat().st_size:
            continue
        size, handle = item.stat().st_size, os.open(item, os.O_RDONLY)
        place = library.mmap(None, size, mmap.PROT_READ, mmap.MAP_SHARED, handle, 0)
        os.close(handle)
        if place in (None, ctypes.c_void_p(-1).value):
            continue
        library.msync(place, size, 2)  # MS_INVALIDATE
        count = -(-size // mmap.PAGESIZE)
        state = ctypes.create_string_buffer(count)
        library.mincore(place, size, state)
        pages += count
        stayed += sum(1 for value in state.raw if value & 1)
        library.munmap(place, size)
    return stayed / max(pages, 1)


def startup(folder: Path, times: int, mode: str) -> None:
    data, first, kept = folder / "data", mode == "first", []
    if not first:
        stop(launch(BUNDLE, data)[0])  # makes the data folder and fills the file cache; not counted
    noted, outside = [], []
    for number in range(times):
        app = BUNDLE
        if first:
            app = folder / str(number) / BUNDLE.name
            app.parent.mkdir()
            subprocess.run(["/bin/cp", "-cR", str(BUNDLE), str(app)], check=True)  # noqa: S603 - APFS clone
        if mode == "cold":
            kept.append(drop_from_cache(BUNDLE))
        process, inside, seen = launch(app, data)
        noted.append(inside)
        outside.append(seen)
        time.sleep(0.5)
        stop(process)
        if first:
            shutil.rmtree(app.parent)
    name = {"startup": "warm start", "cold": "cold start", "first": "first start after installing"}[mode]
    if kept:
        print(f"still in the file cache before a start: at most {max(kept) * 100:.1f}% of the application")
    show(name + ", process start to dashboard", noted)
    show(name + ", seen from outside", outside)
    print("each:", [round(value) for value in noted])


def idle(folder: Path) -> None:
    before = webkit()
    process, _, _ = launch(BUNDLE, folder / "data")
    try:
        time.sleep(20)
        parent = psutil.Process(process.pid)
        # The WebKit processes that appeared with this launch; macOS does not name their owner.
        group = [parent, *parent.children(recursive=True), *(psutil.Process(pid) for pid in webkit() - before)]
        first, begun = sum(sum(p.cpu_times()[:2]) for p in group), time.monotonic()
        arguments = ["/usr/bin/top", "-l", "2", "-s", "30", "-stats", "pid,cpu,power"]
        for item in group:
            arguments += ["-pid", str(item.pid)]
        text = subprocess.run(arguments, capture_output=True, text=True, check=True).stdout  # noqa: S603
        spent, passed = sum(sum(p.cpu_times()[:2]) for p in group) - first, time.monotonic() - begun
        last = text.rsplit("PID", 1)[-1].splitlines()[1:]
        power = sum(float(row.split()[2]) for row in last if len(row.split()) >= 3)
        memory = [p.memory_info().rss / 1048576 for p in group]
        print(f"idle for {passed:.0f} s after 20 s of rest: processor {spent / passed * 100:.2f}% of one core, "
              f"top power figure {power:.1f}, {len(group)} processes")
        print(f"memory: application {memory[0]:.0f} MB, with WebKit {sum(memory):.0f} MB (shared pages counted twice)")
    finally:
        stop(process)


def documents() -> None:
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root / "apps/backend"), str(root / "apps/desktop")]
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desktop")
    import django

    django.setup()
    from openpyxl import load_workbook

    from engine import mac_documents, mac_live
    from engine.mac_bundle import bundle_paths

    mac_documents.paths = lambda: bundle_paths(BUNDLE)  # type: ignore[assignment]

    def timed(act: Callable[[], object]) -> float:
        started = time.perf_counter()
        act()
        return (time.perf_counter() - started) * 1000

    mac_live.Session("writer", "", 0, "plain").close()  # the check of the engine files, as three seconds after launch
    line = "A synthetic line of a long document, with some \u0939\u093f\u0928\u094d\u0926\u0940 in it.\n"
    big = {
        "writer": [line * 100] * 50,
        "sheets": ["\n".join("\t".join(str(row * 7 + column) for column in range(8)) for row in range(1, 201))] * 25,
        "slides": [],
    }
    for kind, parts in big.items():
        session = mac_live.Session(kind, "", 0, "plain")
        try:
            session.send("view")
            for number, part in enumerate(parts):
                if kind == "sheets":
                    session.send("goto", f"A{number * 200 + 1}")
                session.send("text", part)
            if kind == "slides":
                for _ in range(29):
                    session.send("duplicate")
            content = mac_live._export(session)
            if kind == "sheets":
                book = load_workbook(io.BytesIO(content), read_only=True).worksheets[0]
                filled = sum(cell.value is not None for row in book.iter_rows() for cell in row)
                if filled != len(parts) * 200 * 8:
                    raise SystemExit(f"Only {filled} cells arrived")
            size = {"writer": f"{len(parts) * 100} lines, {session.geometry[5] // max(session.geometry[1], 1)} pages",
                    "sheets": f"{len(parts) * 200 * 8} cells", "slides": f"{session.parts} slides"}[kind]
        finally:
            session.close()
        opened, saved, typed = [], [], []
        for _ in range(3):
            started = time.perf_counter()
            again = mac_live.Session(kind, "", 0, "plain", content)
            again.send("view")
            opened.append((time.perf_counter() - started) * 1000)
            try:
                if kind != "slides":
                    typed += [timed(lambda s=again: s.send("text", "a")) for _ in range(20)]  # type: ignore[misc]
                saved.append(timed(lambda s=again: mac_live._export(s)))  # type: ignore[misc]
            finally:
                again.close()
        print(f"{kind}: {size}, file {len(content) / 1024:.0f} KB")
        show("  open to first picture", opened)
        show("  save", saved)
        if typed:
            show("  one letter", typed)


def disk(folder: Path) -> None:
    stop(launch(BUNDLE, folder / "data")[0])
    for name, place in (("application", BUNDLE), ("new data folder", folder / "data")):
        total = sum(item.lstat().st_blocks * 512 for item in place.rglob("*") if not item.is_symlink())
        print(f"{name}: {total / 1048576:.1f} MB")


def main() -> None:
    mode = sys.argv[1]
    times = int(sys.argv[2]) if len(sys.argv) > 2 else {"cold": 8, "first": 2}.get(mode, 20)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name)
        if mode in ("startup", "cold", "first"):
            startup(folder, times, mode)
        elif mode == "idle":
            idle(folder)
        elif mode == "documents":
            documents()
        elif mode == "disk":
            disk(folder)
        else:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
