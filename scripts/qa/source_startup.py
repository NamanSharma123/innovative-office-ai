"""Run the real desktop service twice on an empty private profile, without a GUI."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(ROOT / p) for p in ("apps/backend", "apps/desktop")))
    with tempfile.TemporaryDirectory(prefix="ioai-check-", dir=Path.home().resolve()) as directory:
        for stage in ("fresh", "restart"):
            command = [sys.executable, "-m", "ioai_launcher", "--check", "--data-dir", str(Path(directory) / "profile")]
            result = subprocess.run(  # noqa: S603 - current interpreter and fixed module, no shell
                command, cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True, timeout=90,
            )
            report = json.loads(result.stdout)
            if (result.returncode or report.get("host") != "127.0.0.1" or report.get("debug") is not False
                    or report.get("ready") is not True or report.get("clean_shutdown") is not True
                    or not report.get("ui_files")):
                raise RuntimeError(f"{stage} failed, status {result.returncode}")
            print(stage, report["ui_files"], "assets, startup seconds", report["startup_seconds"])


if __name__ == "__main__":
    main()
