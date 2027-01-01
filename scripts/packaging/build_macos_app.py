"""Build a self-contained, ad-hoc signed Apple Silicon development .app."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps/backend"), str(Path(__file__).resolve().parent)]
import macos_inventory  # noqa: E402
import make_icon  # noqa: E402

from core import __version__  # noqa: E402

DIST = Path(os.environ.get("IOAI_MAC_DIST", ROOT / "build" / "macos-dist")).resolve()
APP = DIST / "Innovative Office AI.app"
UI = ROOT / "apps" / "frontend" / "dist"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-development", action="store_true", help="Use a separate Live bundle identity")
    parser.add_argument("--english-ocr", action="store_true")
    parser.add_argument("--ocr-root", type=Path, default=Path("/opt/homebrew/Cellar/tesseract/5.5.3"),
                        help="Pinned Tesseract 5.5.3 staging directory (build machine only)")
    parser.add_argument("--hindi-ocr", action="store_true")
    parser.add_argument("--translation", action="store_true")
    parser.add_argument("--office", action="store_true", help="Build the restricted office draft helper")
    parser.add_argument("--office-engine", type=Path, help="Pinned original LibreOffice.app to embed")
    args = parser.parse_args()
    if args.office != (args.office_engine is not None):
        parser.error("--office and --office-engine must be specified together")
    if args.hindi_ocr and not args.english_ocr:
        parser.error("--hindi-ocr requires --english-ocr")
    return args


def embed_office_engine(app: Path, source: Path) -> None:
    """Seal the enclosing bundle without replacing the engine's vendor signature."""
    from engine.mac_bundle import bundle_paths, verify_engine

    _, engine = bundle_paths(app)
    if engine.exists() or engine.is_symlink():
        raise ValueError("Choose an unused app bundle; refusing to replace an engine")
    verify_engine(source)
    subprocess.run(  # noqa: S603 - fixed copy tool, paths passed as arguments
        ["/usr/bin/ditto", str(source), str(engine)], check=True,
    )
    verify_engine(engine)
    subprocess.run(  # noqa: S603 - sign only the enclosing bundle
        ["/usr/bin/codesign", "--force", "--sign", "-", str(app)], check=True,
    )
    verify_engine(engine)


def main() -> None:
    args = parse_args()
    if sys.platform != "darwin" or os.uname().machine != "arm64" or sys.maxsize <= 2**32:
        raise SystemExit("The pinned native payload is Apple Silicon only; build with arm64 macOS Python.")
    if not UI.joinpath("index.html").is_file():
        raise SystemExit("Build apps/frontend first so the compiled UI exists.")

    if APP.exists() or APP.with_suffix("").exists():
        raise SystemExit("Choose an unused local output directory")
    if args.office:
        from engine.mac_bundle import verify_engine

        verify_engine(args.office_engine.absolute())
    build_dir = ROOT / "build"
    icon = build_dir / "app-icon.icns"
    make_icon.write(icon)
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--windowed",
        "--icon",
        str(icon),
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
    if args.english_ocr:
        root = args.ocr_root.absolute()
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
    if args.hindi_ocr:
        languages = build_dir / "languages"
        hindi = languages / "hin.traineddata"
        expected = "4c73ffc59d497c186b19d1e90f5d721d678ea6b2e277b719bee4e2af12271825"
        if hashlib.sha256(hindi.read_bytes()).hexdigest() != expected:
            raise SystemExit("Unrecognised Hindi OCR payload")
        command[-1:-1] = ["--add-data", f"{hindi}:language-data",
                          "--add-data", f"{languages / 'LICENSE'}:language-data"]
    if args.translation:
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

    if args.office:
        helpers = APP / "Contents/Helpers"
        helpers.mkdir(exist_ok=True)
        subprocess.run(  # noqa: S603 - fixed native source and compiler
            # Without this the program would refuse every macOS older than the one it was built on.
            ["/usr/bin/clang++", "-std=c++17", "-mmacosx-version-min=11.0", "-I", str(build_dir / "lo-test/include"),
             str(ROOT / "apps/desktop/native/macos_office.cpp"), "-o", str(helpers / "ioai-office")],
            check=True,
        )
    info_path = APP / "Contents" / "Info.plist"
    with info_path.open("rb") as plist_file:
        info = plistlib.load(plist_file)
    if args.live_development:
        info["CFBundleIdentifier"] = "com.innovativeofficeai.desktop.live"
        info["CFBundleName"] = info["CFBundleDisplayName"] = "Innovative Office AI Live"
    info["WKAppBoundDomains"] = ["ioaiapp:"]
    info["NSHighResolutionCapable"] = True
    info["CFBundleShortVersionString"] = info["CFBundleVersion"] = __version__
    info["LSApplicationCategoryType"] = "public.app-category.productivity"
    info["NSHumanReadableCopyright"] = "Copyright (c) 2026 Innovative AI Solutions"
    # macOS itself explains the reason when the application is opened on an older system.
    newest, outside = macos_inventory.load_commands(macos_inventory.native_files(APP))
    if outside:
        raise SystemExit(f"Libraries outside the application: {outside}")
    info["LSMinimumSystemVersion"] = ".".join(map(str, newest))
    with info_path.open("wb") as plist_file:
        plistlib.dump(info, plist_file, sort_keys=True)

    # Include notices with the app itself (a drag-install must not lose its license files).
    notices = APP / "Contents/Resources/IOAI-Notices"
    notices.mkdir()
    for filename in ("NOTICE.md", "LICENSE"):
        shutil.copy2(ROOT / filename, notices / filename)
    shutil.copytree(ROOT / "third_party_licenses", notices / "third_party_licenses")
    parts = macos_inventory.document(APP, __version__, args.office_engine)
    (notices / "components.cdx.json").write_text(json.dumps(parts, indent=1) + "\n", encoding="utf-8")

    # Sign our own app and helper BEFORE embedding the original vendor-signed engine.
    # Never use --deep when signing after embedding: doing so would replace its signature.
    subprocess.run(  # noqa: S603 - fixed macOS code signing tool
        ["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(APP)], check=True,
    )
    if args.office:
        embed_office_engine(APP, args.office_engine.absolute())
    subprocess.run(  # noqa: S603 - fixed macOS code signing tool
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(APP)], check=True,
    )
    print(APP)


if __name__ == "__main__":
    main()
