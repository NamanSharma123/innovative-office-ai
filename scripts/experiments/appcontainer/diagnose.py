"""EXPERIMENT ONLY. Why does LibreOffice not run in a no-capability AppContainer, and what does?

  python scripts/experiments/appcontainer/diagnose.py <report-folder>

For each variant the same launch is made twice: outside an AppContainer (control, must work) and inside. Synthetic
documents in a new temporary folder only. The AppContainer profile is created and deleted by the run.
"""

import json
import os
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(Path(__file__).parent), str(ROOT / "apps/backend"), str(ROOT / "apps/desktop"), str(ROOT / "tests")]
import personal_guard  # noqa: E402

personal_guard.install()
import ac_launch  # noqa: E402
import docx  # noqa: E402
import psutil  # noqa: E402

from core.private_dirs import ensure_private_directory  # noqa: E402
from engine.detect import detect  # noqa: E402
from engine.profile import write_hardened_profile  # noqa: E402
from ioai_launcher.process_group import ProcessGroup  # noqa: E402
from jobs.process_runner import clean_environment  # noqa: E402

SECONDS = 60


def environment(engine, work: Path) -> dict[str, str]:
    env = clean_environment(work / "tmp")
    program = str(engine.soffice.parent)
    env["PATH"] = program + os.pathsep + env["PATH"]
    # Windows refuses to start an AppContainer process without it (bisected). The container cannot read the folder.
    env["LOCALAPPDATA"] = os.environ["LOCALAPPDATA"]
    return env


def direct_environment(engine, work: Path) -> dict[str, str]:
    """soffice.bin run without soffice.exe needs what soffice.exe normally sets."""
    env = environment(engine, work)
    env["URE_BOOTSTRAP"] = "vnd.sun.star.pathname:" + str(engine.soffice.parent / "fundamental.ini")
    return env


def tree(pid: int) -> list[psutil.Process]:
    try:
        root = psutil.Process(pid)
        return [root, *root.children(recursive=True)]
    except psutil.Error:
        return []


def run_variant(engine, base: Path, name: str, contained: bool, program: str, extra: list[str], direct: bool) -> dict:
    work = ensure_private_directory(base / f"{name}-{'in' if contained else 'out'}")
    (work / "tmp").mkdir()
    source = work / "in.docx"
    document = docx.Document()
    document.add_paragraph("synthetic")
    document.save(str(source))
    profile = write_hardened_profile(work / "profile")
    command = [program, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore", "--nologo",
               "--nolockcheck", *extra, "--convert-to", "pdf", "--outdir", str(work / "out"), str(source)]
    (work / "out").mkdir()
    env = direct_environment(engine, work) if direct else environment(engine, work)
    before = ac_launch.pipes()
    result: dict = {"command": [Path(command[0]).name, *command[2:6]]}
    container = ac_launch.AppContainer("ioai.experiment." + secrets.token_hex(4)) if contained else None
    group = ProcessGroup(1536 * 1024 * 1024, 32)
    started = time.monotonic()
    try:
        if container is not None:
            container.__enter__()
            container.grant(work)
            process = ac_launch.launch(container, group, command, env, engine.soffice.parent if direct else work)
        else:
            from subprocess import DEVNULL

            popen = group.spawn(command, env=env, cwd=str(engine.soffice.parent if direct else work),
                                stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL)
            process = None
        pid = process.pid if process else popen.pid  # type: ignore[possibly-undefined]
        code = None
        while time.monotonic() - started < SECONDS:
            code = process.wait(0.2) if process else popen.poll()
            if code is not None or (work / "out" / "in.pdf").exists():
                break
        members = tree(pid)
        result["output_created"] = (work / "out" / "in.pdf").exists()
        result["exit_code"] = code
        result["seconds"] = round(time.monotonic() - started, 1)
        result["processes_alive"] = sorted({p.name() for p in members})
        result["cpu_seconds"] = round(sum(sum(p.cpu_times()[:2]) for p in members), 2)
        created = sorted(name for name in ac_launch.pipes() - before)
        result["pipes_created_during_run"] = created
        result["profile_files"] = sum(1 for p in profile.rglob("*") if p.is_file())
        if process is not None:
            process.close()
    except OSError as error:
        result["launch_error"] = str(error)
    finally:
        group.close()
        if container is not None:
            container.__exit__()
        for _ in range(20):
            shutil.rmtree(work, ignore_errors=True)
            if not work.exists():
                break
            time.sleep(0.2)
    return result


def main() -> int:
    engine = detect()
    if engine.state != "available":
        print("NOT RUN: no supported LibreOffice")
        return 1
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    base = ensure_private_directory(Path(tempfile.mkdtemp(prefix="ioai-ac-")) / "run")
    exe, binary = str(engine.soffice), str(engine.soffice.with_name("soffice.bin"))
    variants = [
        ("soffice-exe", exe, [], False),
        ("soffice-bin-direct", binary, [], True),
    ]
    report = {}
    try:
        for name, program, extra, direct in variants:
            for contained in (False, True):
                key = f"{name} {'in AppContainer' if contained else 'control (no container)'}"
                report[key] = run_variant(engine, base, name, contained, program, extra, direct)
                print(key, json.dumps(report[key]), flush=True)
    finally:
        shutil.rmtree(base.parent, ignore_errors=True)
    (out / "diagnose.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
