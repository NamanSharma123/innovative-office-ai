"""Developer and build step for Windows, needs the internet: the office engine and the live editor's library.

    python scripts/dev/fetch_office_engine_windows.py <new or earlier output folder>

Makes <folder>/office-engine, <folder>/ioai-office.dll and, only for comparing during development,
<folder>/ioai-office-diagnosis.dll, which does not check that it is closed in and must never be packaged. LibreOffice
26.8.3 comes from The Document Foundation; files of unused languages are left out, no file is changed. The
download must match its published SHA-256. Needs Microsoft's C++ compiler. Nothing is installed: Windows Installer only
unpacks the package.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps" / "backend"), str(ROOT / "scripts" / "dev")]

import fetch_office_engine as shared  # noqa: E402

from engine import linux_bundle, windows_bundle  # noqa: E402

PACKAGE = ("https://download.documentfoundation.org/libreoffice/stable/26.8.3/win/x86_64/"
           "LibreOffice_26.8.3_Win_x86-64.msi", "0e6918c273eabbdbbd800ee0dacbbf130a14c13c2e4cec861b06dd59e015bf94")


# Every file of that package, as `linux_bundle.identity` reads it.
COMPLETE = "a87fa20defee051bb5f5eddec63e40bb00fda701f041f57511acc325bb9fe686"
# The package for Windows holds over a hundred languages, those for macOS and Linux only English. The editor never shows
# the engine's own menus, and it checks spelling with Windows itself. English, Spanish and French word lists are also in
# the other two packages; the rest are languages of India and Nepal.
WORD_LISTS = frozenset({"dict-en", "dict-es", "dict-fr", "dict-bn", "dict-gu", "dict-hi", "dict-ne", "dict-te"})


def other_language(name: str) -> bool:
    """Whether this entry, named from the engine's folder, is only for a language that the editor does not use."""
    match PurePosixPath(name).parts:
        case ("share", "extensions", folder, *_):
            return folder.startswith("dict-") and folder not in WORD_LISTS
        case ("program", "resource", folder, *_):
            return folder != "common"
        case ("share", "registry", "res", file):
            return "en-US" not in file
        case ("share", "registry", file):
            return file.startswith("Langpack-") and file != "Langpack-en-US.xcd"
    return False


def copy_smaller(engine: Path, target: Path) -> None:
    """The engine without the other languages. Nothing else is left out or changed."""
    def unneeded(folder: str, names: list[str]) -> list[str]:
        place = Path(folder).relative_to(engine)
        return [name for name in names if other_language((place / name).as_posix())]

    shutil.copytree(engine, target, ignore=unneeded)


def make_smaller(engine: Path) -> None:
    """Takes the other languages out, but only from the files exactly as they were published.

    The copy is made beside the engine, never in a folder of `tempfile`: on Windows that one is closed to all others,
    files made there stay closed after they are moved, and the editor's container cannot load them.
    """
    if linux_bundle.identity(engine) != COMPLETE:
        return
    smaller = engine.with_name(f"{engine.name}-smaller")
    shutil.rmtree(smaller, ignore_errors=True)  # left by a step that was stopped
    copy_smaller(engine, smaller)
    shutil.rmtree(engine)
    smaller.rename(engine)


def unpack(package: Path, target: Path) -> None:
    system = Path(os.environ["SYSTEMROOT"]) / "System32" / "msiexec.exe"
    subprocess.run(f'"{system}" /a "{package}" /qn TARGETDIR="{target}"', check=True, timeout=900)  # noqa: S603


def build(raw: Path, output: Path) -> None:
    for name, expected in shared.HEADERS.items():
        header = raw / "include" / name
        header.parent.mkdir(parents=True, exist_ok=True)
        shared.download(shared._CORE + name, expected, header)
    finder = Path(os.environ["PROGRAMFILES(X86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    studio = subprocess.run([str(finder), "-latest", "-products", "*", "-property", "installationPath"],  # noqa: S603
                            check=True, capture_output=True, text=True).stdout.strip()
    source = ROOT / "apps/desktop/native/macos_office.cpp"
    lines = ["@echo off", f'call "{studio}\\VC\\Auxiliary\\Build\\vcvars64.bat" >nul || exit /b 1']
    for name, extra in ((windows_bundle.HELPER, ""), ("ioai-office-diagnosis.dll", "/DIOAI_DIAGNOSIS")):
        lines.append(f'cl /nologo /std:c++17 /EHsc /O2 /MD /LD /utf-8 /GS /guard:cf /W3 /D_CRT_SECURE_NO_WARNINGS '
                     f'/DNOMINMAX {extra} /I "{raw / "include"}" "{source}" /Fe:"{output / name}" '
                     f'/link /guard:cf ws2_32.lib user32.lib || exit /b 1')
    script = raw / "build.cmd"
    script.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    subprocess.run(["cmd.exe", "/d", "/c", str(script)], cwd=raw, check=True, timeout=600)  # noqa: S603, S607


def main() -> int:
    if sys.platform != "win32" or len(sys.argv) != 2:
        raise SystemExit(__doc__)
    output = Path(sys.argv[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    engine = output / windows_bundle.ENGINE
    with tempfile.TemporaryDirectory(dir=output, ignore_cleanup_errors=True) as raw_name:
        raw = Path(raw_name)
        if not (engine / "program" / "mergedlo.dll").is_file():
            package, fresh = raw / "office.msi", raw / "x"
            shared.download(*PACKAGE, package)
            unpack(package, fresh)
            (fresh / package.name).unlink(missing_ok=True)
            shutil.rmtree(engine, ignore_errors=True)
            fresh.rename(engine)
        print("engine holds", sorted(path.name for path in engine.iterdir()))
        make_smaller(engine)
        found = linux_bundle.identity(engine)
        print("office engine", found, "pinned" if found == windows_bundle.IDENTITY else "NOT the pinned files",
              flush=True)
        if found != windows_bundle.IDENTITY:
            return 1
        build(raw, output)
    print("editor library built")
    return 0


if __name__ == "__main__":
    sys.exit(main())
