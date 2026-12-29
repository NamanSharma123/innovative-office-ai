"""Build an unsigned Apple Silicon .app with WebKit's app-bound scheme in Info.plist."""

from __future__ import annotations

import hashlib
import os
import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = Path(os.environ.get("IOAI_MAC_DIST", ROOT / "build" / "macos-dist")).resolve()
APP = DIST / "Innovative Office AI.app"
UI = ROOT / "apps" / "frontend" / "dist"


def main() -> None:
    if sys.platform != "darwin" or sys.maxsize <= 2**32:
        raise SystemExit("The macOS bundle builder requires 64-bit macOS Python.")
    if not UI.joinpath("index.html").is_file():
        raise SystemExit("Build apps/frontend first so the compiled UI exists.")

    if "IOAI_MAC_DIST" in os.environ and (APP.exists() or APP.with_suffix("").exists()):
        raise SystemExit("Choose an unused local output directory")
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
        str(DIST),
        "--workpath",
        str(build_dir / "macos-work"),
        "--specpath",
        str(build_dir / "macos-spec"),
        str(ROOT / "apps" / "desktop" / "ioai_launcher" / "__main__.py"),
    ]
    # Explicitly opt into the locally installed, pinned Apple Silicon development payload.
    if "--english-ocr" in sys.argv:
        root = Path("/opt/homebrew/Cellar/tesseract/5.5.3")
        library = root / "lib/libtesseract.5.dylib"
        english = root / "share/tessdata/eng.traineddata"
        for source, expected in (
            (library, "cad304ace3dab1d099a4b1b28b1c8c5a56fdd0519ba97ef10a6c76c6d36700f9"),
            (english, "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
        ):
            if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                raise SystemExit("Unrecognised macOS OCR payload")
        command[-1:-1] = [
            "--add-binary", f"{library}:tesseract",
            "--add-data", f"{english}:tesseract/tessdata",
            "--add-data", f"{root / 'LICENSE'}:tesseract",
        ]
    if "--hindi-ocr" in sys.argv:
        languages = build_dir / "languages"
        hindi = languages / "hin.traineddata"
        expected = "4c73ffc59d497c186b19d1e90f5d721d678ea6b2e277b719bee4e2af12271825"
        if hashlib.sha256(hindi.read_bytes()).hexdigest() != expected:
            raise SystemExit("Unrecognised Hindi OCR payload")
        command[-1:-1] = ["--add-data", f"{hindi}:language-data",
                          "--add-data", f"{languages / 'LICENSE'}:language-data"]
    if "--translation" in sys.argv:
        from engine.translate import MODELS, verified

        models = Path(os.environ["IOAI_TRANSLATION_MODELS"])
        for direction, expected_files in MODELS.items():
            if not verified(models, direction):
                raise SystemExit("Translation pack failed verification")
            for filename in (*expected_files, "README.md", "LICENSE"):
                file = models / direction / filename
                if file.is_symlink() or not file.is_file():
                    raise SystemExit("Missing translation pack file")
                command[-1:-1] = ["--add-data", f"{file}:translation-models/{direction}"]
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(
        (str(ROOT / "apps" / "backend"), str(ROOT / "apps" / "desktop"))
    )
    environment["PYINSTALLER_CONFIG_DIR"] = str(build_dir / "pyinstaller-cache")
    subprocess.run(command, cwd=ROOT, env=environment, check=True)  # noqa: S603 - internal PyInstaller command

    if "--office" in sys.argv:
        helpers = APP / "Contents/Helpers"
        helpers.mkdir(exist_ok=True)
        subprocess.run(  # noqa: S603 - fixed native source and compiler
            ["/usr/bin/clang++", "-std=c++17", "-I", str(build_dir / "lo-test/include"),
             str(ROOT / "apps/desktop/native/macos_office.cpp"), "-o", str(helpers / "ioai-office")],
            check=True,
        )
    info_path = APP / "Contents" / "Info.plist"
    with info_path.open("rb") as plist_file:
        info = plistlib.load(plist_file)
    info["WKAppBoundDomains"] = ["ioaiapp:"]
    info["NSHighResolutionCapable"] = True
    with info_path.open("wb") as plist_file:
        plistlib.dump(info, plist_file, sort_keys=True)

    # Re-sign the local, unsigned development bundle after adding the Info.plist policy.
    subprocess.run(  # noqa: S603 - fixed macOS code signing tool
        ["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(APP)], check=True,
    )
    subprocess.run(  # noqa: S603 - fixed macOS code signing tool
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(APP)], check=True,
    )
    print(APP)


if __name__ == "__main__":
    main()
