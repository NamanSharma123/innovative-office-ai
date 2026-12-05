"""EXPERIMENT ONLY (ADR 0005). Not product code, never packaged, not a sandbox.

  python scripts/experiments/low_integrity/worker_boundary.py [report-folder]

Two questions left open by ADR 0005, each measured with the normal-token control first:
1. What can a restricted process reach in a user-private folder, a folder on D:, C:\\Users\\Public and a file that
   the Users group may read? Only new, synthetic canary folders are used, and they are removed.
2. Does the limited worker that does PDF work start and work under the restricted token?
"""

import json
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / "apps/backend"), str(ROOT / "apps/desktop"), str(ROOT / "tests")]

import personal_guard  # noqa: E402

personal_guard.install()

import pypdf  # noqa: E402
from launch import launch, logon_sid_text  # noqa: E402

from core.private_dirs import ensure_private_directory  # noqa: E402
from ioai_launcher.process_group import ProcessGroup  # noqa: E402
from jobs.process_runner import clean_environment, python_command, worker_environment  # noqa: E402

CMD = r"C:\Windows\System32\cmd.exe"


def probe_script(canaries: dict[str, Path]) -> str:
    """cmd.exe is readable by every token, unlike an interpreter installed in the user's profile."""
    lines = ["@echo off"]
    for name, folder in canaries.items():
        for action, command in (
            ("read", f'type "{folder}\\canary.txt"'), ("list", f'dir /b "{folder}"'),
            ("write", f'echo x> "{folder}\\written.txt"'),
        ):
            lines.append(f"({command}) >nul 2>nul && (echo {name} {action} yes) || (echo {name} {action} no)")
    return "\r\n".join(lines) + "\r\n"


def grant(path: Path, rule: str) -> None:
    subprocess.run(  # noqa: S603 - fixed program, folders this experiment created
        [r"C:\Windows\System32\icacls.exe", str(path), "/grant", rule], check=True, capture_output=True
    )


def run(level: str, command: list[str], environment: dict[str, str], work: Path, request: str) -> tuple[int | None, str]:
    stdin_path, stdout_path = work / "stdin.txt", work / "stdout.txt"
    stdin_path.write_text(request + "\n", encoding="utf-8")
    with stdin_path.open("rb") as stdin, stdout_path.open("wb") as stdout, ProcessGroup(1 << 30, 4) as group:
        process = launch(group, level, command, environment, work, stdin, stdout)
        try:
            code = process.wait(60)
        finally:
            process.close()
    return code, stdout_path.read_text(encoding="utf-8", errors="replace")[-2000:]


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "reports" / "isolation-worker").resolve()
    out.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []

    def folder(parent: Path | None) -> Path:
        # A plain mkdir inherits the parent's permissions. tempfile.mkdtemp would make a user-only folder, which
        # would say nothing about what an ordinary folder in that place allows.
        path = (parent or Path(tempfile.gettempdir())) / f"ioai-canary-{uuid.uuid4().hex}"
        path.mkdir()
        made.append(path)
        return path

    results: dict[str, object] = {}
    try:
        canaries = {
            "user_private": ensure_private_directory(folder(None) / "private"),
            "d_drive_folder": folder(Path(ROOT.anchor)),
            "users_public": folder(Path(r"C:\Users\Public")),
            "users_group_may_read": ensure_private_directory(folder(None) / "shared"),
        }
        for path in canaries.values():
            (path / "canary.txt").write_bytes(b"canary")
        grant(canaries["users_group_may_read"], "*S-1-5-32-545:(OI)(CI)RX")
        work = ensure_private_directory(folder(None) / "work")
        grant(work, f"*{logon_sid_text()}:(OI)(CI)M")
        script = work / "probe.cmd"
        script.write_text(probe_script(canaries), encoding="ascii", newline="")
        for level in ("medium", "restricted"):
            code, output = run(level, [CMD, "/d", "/c", str(script)], clean_environment(work), work, "")
            found: dict[str, dict[str, bool]] = {}
            for line in output.splitlines():
                parts = line.split()
                if len(parts) == 3:
                    found.setdefault(parts[0], {})[parts[1]] = parts[2] == "yes"
            results[f"files_{level}"] = found or {"exit": code, "out": output}
            for path in canaries.values():
                (path / "written.txt").unlink(missing_ok=True)

        writer = pypdf.PdfWriter()
        writer.add_blank_page(width=100, height=100)
        source = work / "in.pdf"
        with source.open("wb") as handle:
            writer.write(handle)
        job = {"target": "engine.pdf:run", "workdir": str(work),
               "params": {"operation": "info", "inputs": [str(source)], "staging": str(work), "options": {}}}
        for level in ("medium", "restricted"):
            code, output = run(
                level, python_command("jobs.worker_main"), worker_environment(work, ()), work, json.dumps(job)
            )
            results[f"pdf_worker_{level}"] = {
                "exit": None if code is None else f"0x{code:X}", "worked": '"pages": 1' in output, "out": output,
            }
        # Second attempt: an interpreter copied to a folder this launch is granted, as an installed copy could be.
        copy = ensure_private_directory(folder(None) / "python")
        shutil.copytree(
            sys.base_prefix, copy, dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("site-packages", "__pycache__", "Doc", "include", "tcl", "Scripts", "test"),
        )
        libraries = ensure_private_directory(folder(None) / "libraries")
        site = Path(sys.prefix) / "Lib" / "site-packages"
        for name in ("pypdf", "psutil"):
            if (site / name).is_dir():
                shutil.copytree(site / name, libraries / name, ignore=shutil.ignore_patterns("__pycache__", "tests"))
        code_copy = ensure_private_directory(folder(None) / "code")
        for name in ("jobs", "engine", "core"):
            shutil.copytree(ROOT / "apps/backend" / name, code_copy / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        for path in (copy, libraries, code_copy):
            grant(path, f"*{logon_sid_text()}:(OI)(CI)RX")
        environment = clean_environment(work)
        environment["PYTHONPATH"] = f"{code_copy};{libraries}"
        command = [str(copy / "python.exe"), "-s", "-P", "-B", "-m", "jobs.worker_main"]
        for level in ("medium", "restricted"):
            code, output = run(level, command, environment, work, json.dumps(job))
            results[f"copied_worker_{level}"] = {
                "exit": None if code is None else f"0x{code:X}", "worked": '"pages": 1' in output, "out": output,
            }
        results["python_base"] = sys.base_prefix
        results["virtual_environment"] = sys.prefix
    finally:
        for path in made:
            shutil.rmtree(path, ignore_errors=True)
        results["canaries_removed"] = not any(path.exists() for path in made)
    (out / "worker-boundary.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
