"""Where does editor-open and engine-start time go? Investigation for P1-12. Developer tool.

  .venv\\Scripts\\python.exe benchmarks\\editor_open_breakdown.py [runs]

Conditions are interleaved in one session so that machine drift affects them equally:
  new-profile     what the product does: a new, empty hardened profile per launch
  reused-profile  MEASUREMENT ONLY (rejected by review J1/J2): one profile used again
  seeded-profile  MEASUREMENT ONLY: a new, randomly named copy of an initialised profile
Synthetic files in a temporary folder only. Windows open briefly.
"""

import json
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps/backend"), str(ROOT / "apps/desktop"), str(ROOT / "tests"), str(ROOT / "tests/engine")]

import personal_guard  # noqa: E402

personal_guard.install()

import docx  # noqa: E402
import psutil  # noqa: E402
from editor_probe import processes_under, stop_all, window_titles  # noqa: E402

from core.private_dirs import ensure_private_directory  # noqa: E402
from engine import editor  # noqa: E402
from engine.adapter import create_blank_document  # noqa: E402
from engine.detect import detect  # noqa: E402
from engine.profile import write_hardened_profile  # noqa: E402

CONDITIONS = ("new-profile", "reused-profile", "seeded-profile")


def ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, -(-int(fraction * 100) * len(ordered) // 100) - 1)]


def seed(template: Path, target: Path) -> None:
    shutil.copytree(template, target, ignore=shutil.ignore_patterns(".lock", ".~lock*"))


def open_once(engine, root: Path, profile: Path, source: Path, prepare) -> dict[str, float]:
    marks: dict[str, float] = {}
    started = time.perf_counter()
    # The product removes old profiles at the start of each launch.
    editor.remove_unused_profiles(root)
    marks["cleanup_old_profiles"] = ms(time.perf_counter() - started)
    step = time.perf_counter()
    prepare(profile)
    marks["prepare_profile"] = ms(time.perf_counter() - step)
    step = time.perf_counter()
    process = subprocess.Popen(  # noqa: S603 - detected program, synthetic document
        editor.editor_command(engine, profile, source), env=editor.editor_environment(), cwd=str(profile),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    marks["create_process"] = ms(time.perf_counter() - step)
    try:
        while not any(source.stem in title for title in window_titles(profile)):
            if time.perf_counter() - started > 90:
                raise RuntimeError("editor window not seen")
            time.sleep(0.05)
        marks["window_visible_total"] = ms(time.perf_counter() - started)
    finally:
        stop_all(profile)
        process.wait(timeout=20)
        (source.parent / f".~lock.{source.name}#").unlink(missing_ok=True)
        time.sleep(0.5)
    return marks


def engine_once(engine, workdir: Path) -> dict[str, float]:
    started = time.perf_counter()
    _, timings = create_blank_document(
        engine, "writer", workdir, "b" * 32, threading.Event(), time.monotonic() + 150, lambda _: None
    )
    return {**timings, "total_ms": ms(time.perf_counter() - started)}


def main() -> int:
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    engine = detect()
    if engine.state != "available":
        print("NOT RUN: no supported engine")
        return 1
    report: dict = {"runs": runs, "engine": engine.version, "editor": {}, "headless": {}}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        work = ensure_private_directory(Path(folder) / "bench")
        source = work / "benchmark-open.docx"
        document = docx.Document()
        document.add_paragraph("synthetic")
        document.save(str(source))
        roots = {name: ensure_private_directory(work / name) for name in CONDITIONS}
        reused = write_hardened_profile(work / "reused")
        template = write_hardened_profile(work / "template")
        # One unrecorded launch each: warms the file cache and initialises the reused and template profiles.
        for profile in (reused, template):
            open_once(engine, work / "none", profile, source, lambda _: None)
        report["template_files"] = sum(1 for p in template.rglob("*") if p.is_file())
        sizes = [p.stat().st_size for p in template.rglob("*") if p.is_file()]
        report["template_megabytes"] = round(sum(sizes) / 2**20, 2)
        samples: dict[str, list[dict[str, float]]] = {name: [] for name in CONDITIONS}
        for index in range(runs):
            order = CONDITIONS[index % 3:] + CONDITIONS[:index % 3]
            for name in order:
                if name == "reused-profile":
                    samples[name].append(open_once(engine, work / "none", reused, source, write_hardened_profile))
                    continue
                profile = roots[name] / f"editor-{secrets.token_hex(16)}"
                if name == "new-profile":
                    def prepare(target: Path) -> None:
                        target.mkdir()
                        write_hardened_profile(target)
                else:
                    def prepare(target: Path) -> None:
                        seed(template, target)
                        write_hardened_profile(target)
                samples[name].append(open_once(engine, roots[name], profile, source, prepare))
        report["editor"] = samples
        # Headless engine: the product's new profile each time, against reuse of one (measurement only).
        engine_samples: dict[str, list[dict[str, float]]] = {"new-profile": [], "reused-profile": []}
        keep = ensure_private_directory(work / "engine-reused")
        engine_once(engine, keep)
        for index in range(runs):
            engine_samples["new-profile"].append(
                engine_once(engine, ensure_private_directory(work / f"engine-new-{index}")))
            (keep / "new.docx").unlink(missing_ok=True)
            engine_samples["reused-profile"].append(engine_once(engine, keep))
        report["headless"] = engine_samples
        # Cost of looking for running profiles alone.
        step = time.perf_counter()
        for _ in range(5):
            list(psutil.process_iter(["cmdline"]))
        report["one_process_scan_ms"] = ms((time.perf_counter() - step) / 5)
        assert not processes_under(work)  # noqa: S101 - nothing may be left running
    summary = {}
    for group in ("editor", "headless"):
        for name, rows in report[group].items():
            summary[f"{group} {name}"] = {
                key: {"p50": percentile([r[key] for r in rows], 0.5), "p95": percentile([r[key] for r in rows], 0.95),
                      "max": max(r[key] for r in rows)}
                for key in rows[0]
            }
    report["summary"] = summary
    output = ROOT / "reports" / "editor-open-breakdown.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=1), encoding="utf-8")
    for title, values in summary.items():
        print(title)
        for key, stats in values.items():
            print(f"  {key:24} p50={stats['p50']:>8.1f}  p95={stats['p95']:>8.1f}  max={stats['max']:>8.1f}")
    print({k: report[k] for k in ("template_files", "template_megabytes", "one_process_scan_ms")})
    return 0


if __name__ == "__main__":
    sys.exit(main())
