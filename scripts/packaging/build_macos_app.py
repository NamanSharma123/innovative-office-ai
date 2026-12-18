"""Build an unsigned Apple Silicon .app with WebKit's app-bound scheme in Info.plist."""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "build" / "macos-dist" / "Innovative Office AI.app"
UI = ROOT / "apps" / "frontend" / "dist"


def main() -> None:
    if sys.platform != "darwin" or sys.maxsize <= 2**32:
        raise SystemExit("The macOS bundle builder requires 64-bit macOS Python.")
    if not UI.joinpath("index.html").is_file():
        raise SystemExit("Build apps/frontend first so the compiled UI exists.")

    build_dir = ROOT / "build"
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--windowed",
        "--name",
        "Innovative Office AI",
        "--osx-bundle-identifier",
        "com.innovativeofficeai.desktop",
        "--hidden-import",
        "config.settings.desktop",
        "--hidden-import",
        "config.urls",
        "--collect-submodules",
        "core",
        "--collect-submodules",
        "engine",
        "--collect-submodules",
        "jobs",
        "--collect-submodules",
        "rest_framework",
        "--add-data",
        f"{UI}:ui",
        "--paths",
        str(ROOT / "apps" / "backend"),
        "--paths",
        str(ROOT / "apps" / "desktop"),
        "--distpath",
        str(build_dir / "macos-dist"),
        "--workpath",
        str(build_dir / "macos-work"),
        "--specpath",
        str(build_dir / "macos-spec"),
        str(ROOT / "apps" / "desktop" / "ioai_launcher" / "__main__.py"),
    ]
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(
        (str(ROOT / "apps" / "backend"), str(ROOT / "apps" / "desktop"))
    )
    environment["PYINSTALLER_CONFIG_DIR"] = str(build_dir / "pyinstaller-cache")
    subprocess.run(command, cwd=ROOT, env=environment, check=True)

    info_path = APP / "Contents" / "Info.plist"
    with info_path.open("rb") as plist_file:
        info = plistlib.load(plist_file)
    info["WKAppBoundDomains"] = ["ioaiapp:"]
    info["NSHighResolutionCapable"] = True
    with info_path.open("wb") as plist_file:
        plistlib.dump(info, plist_file, sort_keys=True)

    # Re-sign the local, unsigned development bundle after adding the Info.plist policy.
    subprocess.run(["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(APP)], check=True)
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(APP)], check=True)
    print(APP)


if __name__ == "__main__":
    main()
