"""Builds the UNSIGNED internal alpha package for Windows. Nothing is uploaded or distributed.

Prerequisite: `npm run build` in apps/frontend. Run with the packaging environment:
    .venv-packaging\\Scripts\\python.exe scripts\\packaging\\build_alpha.py
Output: build/alpha/InnovativeOfficeAI-<version>-alpha-win64/ and the same as a .zip, with SHA256SUMS.txt inside.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build" / "alpha"
HERE = Path(__file__).resolve().parent
APP = "InnovativeOfficeAI"
# Development and test code that must not ship.
EXCLUDED = (
    "config.settings.development", "config.settings.engineering", "config.settings.schema", "drf_spectacular",
    "pytest", "_pytest", "mypy", "mypy_django_plugin", "mypy_drf_plugin", "django_stubs_ext", "ruff", "coverage",
    "django.contrib.admin", "tkinter",
)


def version() -> str:
    sys.path.insert(0, str(ROOT / "apps" / "backend"))
    from core import __version__

    return __version__


def version_file(text: str) -> Path:
    numbers = ", ".join((*text.split("."), "0"))
    path = BUILD / "version_info.txt"
    path.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({numbers}), prodvers=({numbers})),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Innovative AI Solutions'),
    StringStruct('FileDescription', 'Innovative Office AI (internal alpha, unsigned)'),
    StringStruct('FileVersion', '{text}'),
    StringStruct('ProductName', 'Innovative Office AI'),
    StringStruct('ProductVersion', '{text}-alpha')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""",
        encoding="utf-8",
    )
    return path


def module_names(folder: Path, package: str) -> list[str]:
    """Modules named in strings (settings, URLs, job targets) are invisible to import analysis."""
    names = []
    for path in sorted((folder / package).rglob("*.py")):
        parts = list(path.relative_to(folder).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        name = ".".join(parts)
        if name not in EXCLUDED and path.name != "uno_worker.py":
            names.append(name)
    return names


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def main() -> int:
    ui = ROOT / "apps" / "frontend" / "dist"
    if not (ui / "index.html").is_file():
        raise SystemExit("build the frontend first")
    BUILD.mkdir(parents=True, exist_ok=True)
    release = version()
    name = f"{APP}-{release}-alpha-win64"
    icon = BUILD / "app.ico"
    subprocess.run([sys.executable, "-I", str(HERE / "make_icon.py"), str(icon)], check=True)  # noqa: S603
    backend, desktop = ROOT / "apps" / "backend", ROOT / "apps" / "desktop"
    hidden = [
        *(m for package in ("config", "core", "engine", "jobs") for m in module_names(backend, package)),
        *module_names(desktop, "ioai_launcher"),
    ]
    arguments = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
        # A console that is hidden at once keeps the standard streams the worker protocol needs.
        "--console", "--hide-console", "hide-early",
        "--name", APP, "--icon", str(icon), "--version-file", str(version_file(release)),
        "--distpath", str(BUILD / "dist"), "--workpath", str(BUILD / "work"), "--specpath", str(BUILD),
        # DRF and Django load many modules from names in settings.
        "--collect-submodules", "rest_framework",
        "--collect-submodules", "django.db.backends.sqlite3",
        # PDFium is a data file beside its Python bindings.
        "--collect-all", "pypdfium2", "--collect-all", "pypdfium2_raw",
        "--paths", str(backend), "--paths", str(desktop),
        "--add-data", f"{ui}{os.pathsep}ui",
        # LibreOffice's own Python runs this file, so it must exist as source.
        "--add-data", f"{backend / 'engine' / 'uno_worker.py'}{os.pathsep}engine",
        *(item for module in hidden for item in ("--hidden-import", module)),
        *(item for module in EXCLUDED for item in ("--exclude-module", module)),
        str(desktop / "ioai_launcher" / "__main__.py"),
    ]
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join((str(backend), str(desktop)))}
    subprocess.run(arguments, check=True, env=environment, cwd=BUILD)  # noqa: S603

    package = BUILD / name
    if package.exists():
        shutil.rmtree(package)
    shutil.copytree(BUILD / "dist" / APP, package / "app")
    for item in ("Install.ps1", "Uninstall.ps1", "README-ALPHA.txt"):
        shutil.copyfile(HERE / "alpha" / item, package / item)
    shutil.copytree(ROOT / "third_party_licenses", package / "third_party_licenses")
    shutil.copyfile(ROOT / "security" / "sbom" / "innovative-office-ai.cdx.json", package / "sbom.cdx.json")
    (package / "VERSION.txt").write_text(f"{release}-alpha (internal, unsigned)\n", encoding="utf-8")
    files = sorted(p for p in package.rglob("*") if p.is_file())
    (package / "SHA256SUMS.txt").write_text(
        "".join(f"{sha256(p)}  {p.relative_to(package).as_posix()}\n" for p in files), encoding="utf-8", newline="\n"
    )
    archive = BUILD / f"{name}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for path in sorted(p for p in package.rglob("*") if p.is_file()):
            target.write(path, Path(name) / path.relative_to(package))
    # Intermediate output; the package folder and the archive are what is kept.
    for intermediate in (BUILD / "dist", BUILD / "work"):
        shutil.rmtree(intermediate, ignore_errors=True)
    size = sum(p.stat().st_size for p in package.rglob("*") if p.is_file())
    print(f"folder {size / 1e6:.1f} MB, zip {archive.stat().st_size / 1e6:.1f} MB, {len(files) + 1} files")
    print(f"zip sha256 {sha256(archive)}")
    print(archive)
    return 0


if __name__ == "__main__":
    sys.exit(main())
