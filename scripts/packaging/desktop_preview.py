"""Produce an unsigned offline desktop development archive on a native Windows or Ubuntu runner."""

import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from build_alpha import EXCLUDED, check_no_developer_code, module_names, sha256

ROOT = Path(__file__).resolve().parents[2]
NAME = "InnovativeOfficeAI"
WINDOWS = sys.platform == "win32"
TARGET = "windows-x64" if WINDOWS else "ubuntu-24.04-x64"


def freeze(work: Path) -> Path:
    backend = ROOT / "apps/backend"
    desktop = ROOT / "apps/desktop"
    ui = ROOT / "apps/frontend/dist"
    if not (ui / "index.html").is_file():
        raise RuntimeError("Missing compiled UI")
    modules = [m for pkg in ("config", "core", "engine", "jobs") for m in module_names(backend, pkg)]
    modules.extend(module_names(desktop, "ioai_launcher"))
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onedir",
        "--console",
        "--name",
        NAME,
        "--copy-metadata",
        "pywebview",
        "--paths",
        str(backend),
        "--paths",
        str(desktop),
        "--collect-submodules",
        "rest_framework",
        "--collect-submodules",
        "django.db.backends.sqlite3",
        "--add-data",
        f"{ui}{os.pathsep}ui",
    ]
    if WINDOWS:
        args.extend(["--hide-console", "hide-early"])
        modules.append("webview.platforms.edgechromium")
        for file in ("uno_worker.py", "editor_agent.py"):
            args.extend(["--add-data", f"{backend / 'engine' / file}{os.pathsep}engine"])
    else:
        modules.extend(["webview.platforms.gtk", "gi.repository.Gtk", "gi.repository.WebKit2", "gi.repository.Soup"])
    for name in ("pypdfium2", "pypdfium2_raw", "ctranslate2", "sentencepiece"):
        args.extend(["--collect-all", name])
    for name in modules:
        args.extend(["--hidden-import", name])
    for name in EXCLUDED:
        args.extend(["--exclude-module", name])
    args.append(str(desktop / "ioai_launcher/__main__.py"))
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(backend), str(desktop))))
    subprocess.run(args, cwd=work, check=True, env=env)  # noqa: S603 - fixed local build entry
    check_no_developer_code(work / "build")
    return work / "dist" / NAME


def smoke(folder: Path) -> None:
    exe = folder / (NAME + (".exe" if WINDOWS else ""))
    with tempfile.TemporaryDirectory(dir=Path.home().resolve()) as directory:
        for index, label in enumerate(("first", "second", "first", "second")):
            profile = Path(directory) / label
            result = subprocess.run(  # noqa: S603 - local build
                [str(exe), "--check", "--data-dir", str(profile)],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode:
                raise RuntimeError(f"Desktop startup failed ({result.returncode})")
            status = json.loads(result.stdout)
            if not (
                status.get("ready") is True
                and status.get("clean_shutdown") is True
                and status.get("debug") is False
                and status.get("host") == "127.0.0.1"
                and status.get("ui_files", 0) > 0
            ):
                raise RuntimeError("Startup policy failed")
            (database,) = profile.rglob("app.sqlite3")
            if not database.resolve().is_relative_to(profile):
                raise RuntimeError("Profile database outside private directory")
            with closing(sqlite3.connect(database)) as db, db:
                if index < 2:
                    db.execute("CREATE TABLE preview_marker (profile TEXT)")
                    db.execute("INSERT INTO preview_marker VALUES (?)", (label,))
                if db.execute("SELECT profile FROM preview_marker").fetchall() != [(label,)]:
                    raise RuntimeError("Wrong profile after restart")
            print(TARGET, label, status["ui_files"], "assets, seconds", status["startup_seconds"])


def review(folder: Path) -> None:
    for item in folder.rglob("*"):
        if item.is_symlink() and (
            item.readlink().is_absolute() or not item.resolve(strict=True).is_relative_to(folder)
        ):
            raise RuntimeError("Unexpected package link")
        if item.suffix.lower() in {".key", ".pfx", ".p12", ".gguf", ".sqlite3", ".db", ".log", ".env"}:
            raise RuntimeError("Unexpected private or generated file")
        if item.name in {".git", ".env", "instance.lock", "MODEL-MANIFEST.json"}:
            raise RuntimeError("Unexpected runtime data")
    for file in ("LICENSE", "NOTICE.md"):
        shutil.copy2(ROOT / file, folder)
    shutil.copytree(ROOT / "third_party_licenses", folder / "third_party_licenses")
    instructions = (
        "Start InnovativeOfficeAI.exe on Windows x64 with WebView2 installed."
        if WINDOWS
        else "Run ./start.sh on Ubuntu 24.04 x64 with GTK 3 and WebKitGTK 4.1 installed."
    )
    (folder / "README.txt").write_text(
        "Internal unsigned development preview. Synthetic data only.\n"
        + instructions
        + "\nPython and the compiled UI are included. No online setup.\n"
        "No Office engine, OCR data, translation packs or AI models are shipped here.\n"
        "Do not redistribute as a commercial installer.\n",
        encoding="utf-8",
    )
    if not WINDOWS:
        launcher = folder / "start.sh"
        launcher.write_text("""#!/bin/sh
set -eu
umask 077
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
profile=$(mktemp -d "$HOME/ioai-development.XXXXXXXX")
exec "$base/InnovativeOfficeAI" --linux-development --data-dir "$profile"
""")
        launcher.chmod(0o755)


def main() -> None:
    if sys.platform not in ("linux", "win32") or platform.machine().lower() not in ("x86_64", "amd64"):
        raise SystemExit("Requires a native x64 Windows or Linux build host")
    output = ROOT / "build/preview"
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        package = freeze(Path(tmp).resolve())
        review(package)
        smoke(package)
        name = output / (NAME + "-dev-" + TARGET)
        artifact = Path(shutil.make_archive(str(name), "zip" if WINDOWS else "gztar", package.parent, package.name))
        (output / "SHA256SUMS.txt").write_text(f"{sha256(artifact)}  {artifact.name}\n", encoding="ascii")


if __name__ == "__main__":
    main()
