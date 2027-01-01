"""Developer and build step for Windows, needs the internet: the office engine and the live editor's library.

    python scripts/dev/fetch_office_engine_windows.py <new or earlier output folder>

Makes <folder>/office-engine, <folder>/ioai-office.dll and, only for comparing during development,
<folder>/ioai-office-diagnosis.dll, which does not check that it is closed in and must never be packaged. LibreOffice
26.8.3 comes unchanged from The Document Foundation; the download must match its published SHA-256. Needs Microsoft's
C++ compiler. Nothing is installed: Windows Installer only unpacks the package.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps" / "backend"), str(ROOT / "scripts" / "dev")]

import fetch_office_engine as shared  # noqa: E402

from engine import linux_bundle, windows_bundle  # noqa: E402

PACKAGE = ("https://download.documentfoundation.org/libreoffice/stable/26.8.3/win/x86_64/"
           "LibreOffice_26.8.3_Win_x86-64.msi", "0e6918c273eabbdbbd800ee0dacbbf130a14c13c2e4cec861b06dd59e015bf94")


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
        print("office engine", linux_bundle.identity(engine), flush=True)
        build(raw, output)
    print("editor library built")
    return 0


if __name__ == "__main__":
    sys.exit(main())
