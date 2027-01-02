"""Produce an unsigned offline desktop development archive on a native Windows or Ubuntu runner."""

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "backend"))

import package_inventory  # noqa: E402
from build_alpha import EXCLUDED, add_recognition, add_runtime, check_no_developer_code, module_names, sha256  # noqa: E402

NAME = "InnovativeOfficeAI"
WINDOWS = sys.platform == "win32"
TARGET = "windows-x64" if WINDOWS else "ubuntu-24.04-x64"
# A folder made by scripts/dev/fetch_language_files.py. Without it the preview has no Hindi reading and no translation.
LANGUAGES = os.environ.get("IOAI_PACKAGE_LANGUAGES")
# Ubuntu's own packages. A computer without internet gets them from the offline kit (ubuntu_offline_kit.py).
DEPENDS = ("libgtk-3-0t64", "libwebkit2gtk-4.1-0", "gir1.2-gtk-3.0", "gir1.2-webkit2-4.1", "libgirepository-2.0-0",
           "libtesseract5", "tesseract-ocr-eng", "libenchant-2-2", "hunspell-en-us", "hunspell-en-gb", "hunspell-hi",
           "fontconfig", "fonts-liberation", "fonts-lohit-deva", "libxinerama1", "libcups2t64", "libnss3")
# A folder made by scripts/dev/fetch_office_engine.py or fetch_office_engine_windows.py: the private office engine and
# the editor's library.
OFFICE = os.environ.get("IOAI_PACKAGE_OFFICE")


def language_files(folder: Path) -> list[str]:
    """PyInstaller options for the Hindi recognition data and both translation models, each checked against its pin."""
    from engine.ocr import APP_LANGUAGE_DATA
    from engine.translate import MODELS, verified

    hindi = folder / "hin.traineddata"
    if sha256(hindi) != APP_LANGUAGE_DATA["hin"]:
        raise RuntimeError("Unrecognised Hindi recognition data")
    options = ["--add-data", f"{hindi}{os.pathsep}language-data"]
    for direction, files in MODELS.items():
        if not verified(folder, direction):
            raise RuntimeError("Unrecognised translation model")
        notices = [name for name in ("README.md", "LICENSE", "LICENSE-CC-BY-4.0")
                   if (folder / direction / name).is_file()]
        if "LICENSE" not in notices:
            raise RuntimeError("Translation model without its licence")
        for name in (*files, *notices):
            options.extend(["--add-data", f"{folder / direction / name}{os.pathsep}translation-models/{direction}"])
    return options


def windows_icon(work: Path) -> Path:
    icon = work / "app.ico"
    if not icon.is_file():
        subprocess.run(  # noqa: S603 - fixed local tool
            [sys.executable, "-I", str(ROOT / "scripts/packaging/make_icon.py"), str(icon)], check=True)
    return icon


def revision() -> str:
    serial = os.environ.get("GITHUB_RUN_NUMBER", "0")
    if not serial.isascii() or not serial.isdecimal():
        raise ValueError("Invalid preview revision")
    return serial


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
        args.extend(["--hide-console", "hide-early", "--icon", str(windows_icon(work))])
        modules.append("webview.platforms.edgechromium")
        for file in ("uno_worker.py", "editor_agent.py"):
            args.extend(["--add-data", f"{backend / 'engine' / file}{os.pathsep}engine"])
    else:
        modules.extend(["webview.platforms.gtk", "gi.repository.Gtk", "gi.repository.WebKit2", "gi.repository.Soup",
                        "cairo", "gi._gi_cairo"])
    for name in ("pypdfium2", "pypdfium2_raw", "ctranslate2", "sentencepiece"):
        args.extend(["--collect-all", name])
    if LANGUAGES:
        args.extend(language_files(Path(LANGUAGES).resolve(strict=True)))
    for name in modules:
        args.extend(["--hidden-import", name])
    for name in EXCLUDED:
        args.extend(["--exclude-module", name])
    args.append(str(desktop / "ioai_launcher/__main__.py"))
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(backend), str(desktop))))
    subprocess.run(args, cwd=work, check=True, env=env)  # noqa: S603 - fixed local build entry
    check_no_developer_code(work / "build")
    if WINDOWS:
        add_runtime(work / "dist" / NAME / "_internal")
        # CTranslate2 brings NVIDIA's cuDNN loader. The product uses the processor only.
        for unused in (work / "dist" / NAME / "_internal").rglob("cudnn*.dll"):
            unused.unlink()
    if OFFICE:
        from engine import linux_bundle, windows_bundle

        bundle = windows_bundle if WINDOWS else linux_bundle
        helper, engine = bundle.packaged(Path(OFFICE).resolve(strict=True))
        bundle.verify_engine(engine)
        inside = work / "dist" / NAME / "_internal"
        shutil.copy2(helper, inside)
        shutil.copytree(engine, inside / bundle.ENGINE, symlinks=True)
    return work / "dist" / NAME


def smoke(folder: Path) -> None:
    exe = folder / (NAME + (".exe" if WINDOWS else ""))
    sys.path.insert(0, str(ROOT / "scripts/qa"))
    from profile_checks import verify

    with tempfile.TemporaryDirectory(dir=Path.home().resolve()) as root:
        profile = Path(root) / "unused"
        rejected = subprocess.run(  # noqa: S603 - packaged executable under test
            [str(exe), "--check", "--ui-dir", root, "--data-dir", str(profile)],
            capture_output=True,
            timeout=60,
        )
        if rejected.returncode != 2 or profile.exists():
            raise RuntimeError("Packaged UI override must be refused before profile creation")
    verify([str(exe)])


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
    if WINDOWS and LANGUAGES:  # Ubuntu takes Tesseract from its own package.
        add_recognition(folder / "_internal", folder, Path(LANGUAGES))
    from core import __version__
    from engine.linux_bundle import ENGINE

    office = re.search(r"stable/([0-9.]+)/", (ROOT / "scripts/dev/fetch_office_engine.py").read_text(encoding="utf-8"))
    if office is None:
        raise RuntimeError("The version of the office engine is unknown")
    parts = package_inventory.document(folder, __version__, ENGINE, office[1] if OFFICE else None, TARGET)
    (folder / package_inventory.NAME).write_text(json.dumps(parts, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("component list:", len(parts["components"]), "parts, unlisted:", parts["metadata"]["properties"])
    instructions = (
        "Start Start-Office.cmd on Windows x64 with WebView2 installed."
        if WINDOWS
        else "Run ./start.sh on Ubuntu 24.04 x64 with GTK 3 and WebKitGTK 4.1. Data stays in ~/.ioai-gtk-preview."
    )
    (folder / "README.txt").write_text(
        "Internal unsigned development preview. Synthetic data only.\n"
        + instructions
        + "\nPython and the compiled UI are included. No online setup.\n"
        + ("Hindi recognition data and the English and Hindi translation models are included.\n"
           "No AI models are shipped here.\n" + ("" if OFFICE else "No Office engine is shipped here.\n")
           if LANGUAGES else
           "No Office engine, OCR data, translation packs or AI models are shipped here.\n")
        + "Do not redistribute as a commercial installer.\n",
        encoding="utf-8",
    )
    if WINDOWS:
        (folder / "Start-Office.cmd").write_text(
            "@echo off\nif not defined LOCALAPPDATA exit /b 1\n"
            '"%~dp0InnovativeOfficeAI.exe" --data-dir "%LOCALAPPDATA%\\InnovativeOfficeAI-Preview"\n',
            encoding="ascii",
        )
    else:
        launcher = folder / "start.sh"
        launcher.write_text("""#!/bin/sh
set -eu
umask 077
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
profile="${HOME:?}/.ioai-gtk-preview"
exec "$base/InnovativeOfficeAI" --linux-development --data-dir "$profile"
""")
        launcher.chmod(0o755)


def windows_preview(package: Path, work: Path) -> Path:
    """Exercise current-user setup, an in-place reinstall and removal in a disposable folder."""
    folder = work / "kit" / "InnovativeOfficeAI-Preview"
    folder.mkdir(parents=True)
    for attempt in range(10):
        try:
            package.rename(folder / "app")
            break
        except PermissionError:  # the program has just run, and Windows may still be looking at its files
            if attempt == 9:
                raise
            time.sleep(1)
    for script in ("Install.ps1", "Uninstall.ps1"):
        shutil.copy2(ROOT / "scripts/packaging/alpha" / script, folder)
    (folder / "VERSION.txt").write_text(f"0.1.0-dev{revision()}\n", encoding="ascii")
    (folder / "README-ALPHA.txt").write_text(
        "Unsigned development preview only. Requires WebView2. See app/README.txt.\n"
        "If local policy permits scripts, use .\\Install.ps1 for this account. "
        "Use -Upgrade for an installed preview. Quit before upgrades.\n"
        "Run Uninstall.ps1 from the installed folder to remove program files. "
        "Keep documents outside the application folder.\n", encoding="ascii"
    )
    manifest = "".join(
        f"{sha256(item)}  {item.relative_to(folder).as_posix()}\n"
        for item in sorted(folder.rglob("*")) if item.is_file()
    )
    (folder / "SHA256SUMS.txt").write_text(manifest, encoding="utf-8", newline="\n")
    target = work / "Installed Preview"
    shell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"

    # The runner uses pwsh. Its module path can shadow Windows PowerShell's
    # built-in Microsoft.PowerShell.Utility module, which supplies Get-FileHash.
    setup_env = dict(os.environ, PSMODULEPATH=str(shell.parent / "Modules"))

    def run(script: Path, *args: str) -> None:
        subprocess.run(  # noqa: S603 - checked in installer, no elevation or policy override
            [shell, "-NoProfile", "-NonInteractive", "-File", script, *args], check=True, timeout=900, env=setup_env
        )

    for flags in ((), ("-Upgrade",)):
        run(folder / "Install.ps1", "-Target", str(target), "-NoShortcut", *flags)
        smoke(target / "app")
    sentinel = target / "retained.txt"
    sentinel.write_text("synthetic", encoding="ascii")
    run(target / "Uninstall.ps1")
    if (target / "app").exists() or sentinel.read_text(encoding="ascii") != "synthetic":
        raise RuntimeError("Preview removal check failed")
    print("PASS per-user preview setup, reinstall, startup and removal")
    return folder


def debian_preview(package: Path, work: Path, output: Path) -> Path:
    """Build a relocatable development payload, then check the real extracted files."""
    slug = "innovative-office-ai-preview"
    version = f"0.1.0~dev{revision()}"
    tree = work / "deb-root"
    destination = Path("opt") / slug
    shutil.copytree(package, tree / destination, symlinks=True)
    control = tree / "DEBIAN"
    control.mkdir(mode=0o755)
    (control / "control").write_text(f"""Package: {slug}
Version: {version}
Section: office
Priority: optional
Architecture: amd64
Maintainer: Innovative Office AI <development@innovative-office-ai.invalid>
Depends: {", ".join(DEPENDS)}
Description: Innovative Office AI desktop development preview
 Synthetic tests only. Requires Ubuntu 24.04 with desktop dependencies.
""", encoding="ascii")
    entry = tree / "usr/share/applications"
    entry.mkdir(parents=True)
    (entry / f"{slug}.desktop").write_text(f"""[Desktop Entry]
Type=Application
Name=Innovative Office AI (Development)
Exec=/{destination}/start.sh
Icon={slug}
StartupWMClass={slug}
Terminal=false
Categories=Office;
""", encoding="ascii")
    icons = entry.parent / "pixmaps"
    icons.mkdir()
    shutil.copy2(ROOT / "apps/frontend/src/assets/logo.png", icons / f"{slug}.png")
    artifact = output / f"{slug}_{version}_amd64.deb"
    tool = "/usr/bin/dpkg-deb"
    subprocess.run(  # noqa: S603 - fixed tool and validated paths
        [tool, "--root-owner-group", "-Zgzip", "-z2", "--build", tree, artifact], check=True
    )
    extracted = work / "extracted"
    subprocess.run([tool, "--extract", artifact, extracted], check=True)  # noqa: S603
    installed = extracted / destination
    if not os.access(installed / "start.sh", os.X_OK):
        raise RuntimeError("Missing desktop launcher in DEB")
    smoke(installed)
    return artifact


def main() -> None:
    if sys.platform not in ("linux", "win32") or platform.machine().lower() not in ("x86_64", "amd64"):
        raise SystemExit("Requires a native x64 Windows or Linux build host")
    output = ROOT / "build/preview"
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        package = freeze(Path(tmp).resolve())
        review(package)
        smoke(package)
        if WINDOWS:
            package = windows_preview(package, Path(tmp))
            if OFFICE:
                import windows_kit

                # Too large to be packed twice: the folder itself is the result.
                kit = windows_kit.make(package, Path(tmp), windows_icon(Path(tmp).resolve()))
                shutil.move(kit, output / kit.name)
                return
        name = output / (NAME + "-dev-" + TARGET)
        artifact = Path(shutil.make_archive(str(name), "zip" if WINDOWS else "gztar", package.parent, package.name))
        packages = [artifact]
        if not WINDOWS:
            packages.append(debian_preview(package, Path(tmp), output))
        (output / "SHA256SUMS.txt").write_text(
            "".join(f"{sha256(item)}  {item.name}\n" for item in packages), encoding="ascii", newline="\n"
        )


if __name__ == "__main__":
    main()
