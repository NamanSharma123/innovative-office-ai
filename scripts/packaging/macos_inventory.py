"""What the Mac application is made of: component list (CycloneDX 1.6), license texts and the oldest macOS it runs on.

Usage: macos_inventory.py APP            check a finished application and print a summary
       macos_inventory.py --collect      copy the license texts of this build machine to third_party_licenses/macos
Every native file must belong to a component named here. One that does not stops the build. Not a legal review.
"""

import json
import plistlib
import re
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXTS = ROOT / "third_party_licenses/macos"
CELLAR = Path("/opt/homebrew/Cellar")
ENGINE = "Contents/Helpers/LibreOffice.app"
MACHO = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
# Libraries beside Tesseract, taken from Homebrew on the build machine: file, formula, declared license.
NATIVE = {
    "libtesseract.5.dylib": ("tesseract", "Apache-2.0"),
    "libleptonica.6.dylib": ("leptonica", "BSD-2-Clause"),
    "libarchive.13.dylib": ("libarchive", "BSD-2-Clause"),
    "libb2.1.dylib": ("libb2", "CC0-1.0"),
    "libgif.dylib": ("giflib", "MIT"),
    "libjpeg.8.dylib": ("jpeg-turbo", "IJG AND BSD-3-Clause AND Zlib"),
    "liblz4.1.dylib": ("lz4", "BSD-2-Clause"),
    "libzstd.1.dylib": ("zstd", "BSD-3-Clause OR GPL-2.0-only"),
    "libcrypto.3.dylib": ("openssl@3", "Apache-2.0"),
    "libssl.3.dylib": ("openssl@3", "Apache-2.0"),
}
OWN = {"Contents/MacOS/Innovative Office AI", "Contents/Helpers/ioai-office"}


def native_files(app: Path) -> list[Path]:
    """Every program and library of the application except the vendor-signed engine."""
    found = []
    for item in app.rglob("*"):
        if item.is_symlink() or not item.is_file() or item.is_relative_to(app / ENGINE):
            continue
        with item.open("rb") as handle:
            if handle.read(4) in MACHO:
                found.append(item)
    return sorted(found)


def load_commands(files: list[Path]) -> tuple[tuple[int, ...], list[str]]:
    """The newest system any file was built for, and every library path that points outside application and system."""
    newest: tuple[int, ...] = (11, 0)
    outside = []
    for item in files:
        text = subprocess.run(["/usr/bin/otool", "-arch", "arm64", "-l", str(item)],  # noqa: S603 - read only
                              capture_output=True, text=True, check=True).stdout
        kind = ""
        for line in map(str.strip, text.splitlines()):
            if line.startswith("cmd "):
                kind = line[4:]
            elif line.startswith("minos ") or kind == "LC_VERSION_MIN_MACOSX" and line.startswith("version "):
                newest = max(newest, tuple(int(part) for part in line.split()[1].split(".")))
            elif kind != "LC_ID_DYLIB" and (
                match := re.match(r"(?:name|path) (?!/usr/lib/|/System/Library/)(/\S+)", line)
            ):
                outside.append(f"{item.name}: {match[1]}")
    return newest, outside


def python_packages() -> dict[str, metadata.Distribution]:
    """Runtime pins that are installed here. Windows-only and Linux-only pins are not."""
    lock = (ROOT / "requirements/runtime.lock").read_text(encoding="utf-8")
    found = {}
    for name in re.findall(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==", lock, re.M):
        try:
            found[name.lower()] = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
    return found


# What the package declares, where its metadata is free text and not an SPDX expression.
DECLARED = {
    "clr-loader": "MIT",  # its package names no licence; the LICENSE file of pythonnet/clr-loader does
    "pypdfium2": "BSD-3-Clause AND Apache-2.0",  # and the parts of PDFium, whose texts are included one by one
    "pygobject": "LGPL-2.1-or-later",
    "pywebview": "BSD-3-Clause",
    "sqlparse": "BSD-3-Clause",
    "waitress": "ZPL-2.1",
}


def declared(name: str, package: metadata.Distribution) -> str:
    value = DECLARED.get(name) or package.metadata.get("License-Expression") or package.metadata.get("License") or ""
    if not re.fullmatch(r"[A-Za-z0-9.+-]+( (AND|OR|WITH) [A-Za-z0-9.+-]+)*", value):
        raise SystemExit(f"No clear license is declared for {name}: {value[:60]!r}")
    return value


def owner_of(item: Path, app: Path, folders: dict[str, str]) -> str | None:
    place = item.relative_to(app)
    if str(place) in OWN:
        return "innovative-office-ai"
    if item.name in NATIVE:
        return NATIVE[item.name][0]
    parts = place.parts[2:]  # after Contents/Frameworks or Contents/Resources
    if parts[0] in ("Python", "Python.framework", "python3.14", "python3__dot__14") or item.name == "Python":
        return "cpython"
    for part in (parts[0], parts[0].split(".")[0], parts[0].split("__")[0]):
        if part in folders:
            return folders[part]
    return None


def components(app: Path, engine: Path | None = None) -> list[dict[str, object]]:
    packages = python_packages()
    folders = {}
    for name, package in packages.items():
        for file in package.files or []:
            top = file.parts[0]
            if not top.endswith((".dist-info", ".pth")) and top not in ("..", "__pycache__"):
                folders[top if len(file.parts) > 1 else top.split(".")[0]] = name
    owned: dict[str, list[str]] = {}
    unknown = []
    for item in native_files(app):
        owner = owner_of(item, app, folders)
        if owner is None:
            unknown.append(str(item.relative_to(app)))
        else:
            owned.setdefault(owner, []).append(item.name)
    if unknown:
        raise SystemExit(f"Native files that belong to no listed component: {unknown}")

    def native(name: str) -> list[dict[str, str]]:
        return [{"name": "ioai:native-file", "value": value} for value in sorted(set(owned.get(name, [])))]

    found: list[dict[str, object]] = []
    for name, package in sorted(packages.items()):
        found.append({"type": "library", "name": name, "version": package.version,
                      "purl": f"pkg:pypi/{name}@{package.version}",
                      "licenses": [{"expression": declared(name, package)}], "properties": native(name)})
    for formula, terms in sorted({value for key, value in NATIVE.items() if value[0] in owned}):
        version = max((item.name for item in (CELLAR / formula).iterdir()), default="unknown",
                      key=lambda text: [int(part) for part in re.findall(r"\d+", text)])
        found.append({"type": "library", "name": formula, "version": version,
                      "purl": f"pkg:brew/{formula.replace('@', '%40')}@{version}",
                      "licenses": [{"expression": terms}], "properties": native(formula)})
    found.append({"type": "platform", "name": "cpython", "version": sys.version.split()[0],
                  "licenses": [{"expression": "PSF-2.0"}], "properties": native("cpython")})
    found.append({"type": "application", "name": "pyinstaller-bootloader", "version": metadata.version("pyinstaller"),
                  "licenses": [{"license": {"name": "GPL-2.0-or-later with the PyInstaller bootloader exception"}}],
                  "description": "Starts the application; the exception allows applications under any terms"})
    engine = engine or app / ENGINE  # while building, the engine is not inside yet
    if engine.is_dir():
        with (engine / "Contents/Info.plist").open("rb") as handle:
            version = plistlib.load(handle)["CFBundleShortVersionString"]
        found.append({"type": "application", "name": "libreoffice", "version": version,
                      "licenses": [{"expression": "MPL-2.0"}],
                      "description": "Original vendor-signed engine; its own license list is inside it"})
    sys.path.insert(0, str(ROOT / "scripts/diagnostics"))
    from sbom import model_components, npm_components

    # The interface uses the fonts of the system; a font package counts only when its files are really inside.
    fonts = any(app.glob("Contents/Resources/ui/assets/*.woff2"))
    lock = json.loads((ROOT / "apps/frontend/package-lock.json").read_text(encoding="utf-8"))["packages"]
    found += [part | {"licenses": [{"expression": lock[f"node_modules/{part['name']}"]["license"]}]}
              for part in npm_components(ROOT / "apps/frontend/package-lock.json")
              if fonts or not str(part["name"]).startswith("@fontsource")]
    if (app / "Contents/Resources/translation-models").is_dir():
        found += model_components()
    for language, place in (("eng", "tesseract/tessdata"), ("hin", "language-data")):
        if (app / f"Contents/Resources/{place}/{language}.traineddata").is_file():
            found.append({"type": "machine-learning-model", "name": f"tessdata-{language}",
                          "licenses": [{"expression": "Apache-2.0"}]})
    return found


def document(app: Path, version: str, engine: Path) -> dict[str, object]:
    return {"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
            "metadata": {"component": {
                "type": "application", "name": "innovative-office-ai-macos", "version": version}},
            "components": components(app, engine)}


def collect() -> None:
    """License texts of what only the Mac application contains."""
    if TEXTS.exists():
        shutil.rmtree(TEXTS)
    rows = []

    def keep(name: str, version: str, terms: str, sources: list[Path]) -> None:
        target = TEXTS / name
        target.mkdir(parents=True)
        repeated = len({source.name for source in sources}) < len(sources)  # a number keeps every text
        names = [f"{number:02}-{s.name}" if repeated else s.name for number, s in enumerate(sources)]
        for source, kept in zip(sources, names, strict=True):
            shutil.copyfile(source, target / kept)
        rows.append(f"| {name} | {version} | {terms} | {', '.join(names) or 'MISSING'} |")

    for formula, terms in sorted(set(NATIVE.values())):
        root = max((CELLAR / formula).iterdir(), key=lambda p: [int(part) for part in re.findall(r"\d+", p.name)])
        texts = sorted(p for p in root.iterdir() if re.match(r"(?i)(licen[cs]e|copying|notice)", p.name))
        keep(formula, root.name, terms, texts)
        header = root / "include/leptonica/allheaders.h"
        if formula == "leptonica" and not texts and header.is_file():  # its license is only in the source files
            comment = header.read_text(encoding="utf-8").split("*/", 1)[0] + "*/\n"
            (TEXTS / formula / "LICENSE-from-source-header.txt").write_text(comment, encoding="utf-8")
            rows[-1] = rows[-1].replace("MISSING", "LICENSE-from-source-header.txt")
    keep("cpython", sys.version.split()[0], "PSF-2.0 and others",
         [Path(json.__file__).parents[1] / "LICENSE.txt"])
    starter = metadata.distribution("pyinstaller")
    keep("pyinstaller-bootloader", starter.version, "GPL-2.0-or-later with the PyInstaller bootloader exception",
         [Path(str(starter.locate_file(str(f)))) for f in starter.files or [] if Path(str(f)).name == "COPYING.txt"])
    for name, package in sorted(python_packages().items()):
        base = Path(str(package.locate_file("")))
        texts = [base / str(f) for f in package.files or []
                 if re.search(r"(?i)(^|/)(licen[cs]e|copying|notice)[^/]*$|\.dist-info/licenses/", str(f))
                 and not str(f).endswith((".py", ".pyc"))]
        shared = ROOT / "third_party_licenses/python" / name
        if name in ("numpy", "pillow") or not shared.is_dir():  # their Mac wheels contain other libraries
            about = [base / str(f) for f in package.files or [] if str(f).endswith(".dist-info/METADATA")]
            keep(name, package.version, package.metadata.get("License-Expression") or package.metadata.get("License")
                 or "see METADATA", texts or about)
    TEXTS.joinpath("INVENTORY.md").write_text(
        "# License texts of the Mac application\n"
        "Generated by `scripts/packaging/macos_inventory.py --collect`. Not a legal review. Python packages that are\n"
        "the same on every system are in `../python`. Where only METADATA is listed, the package declares its license\n"
        "there and ships no text. LibreOffice, the recognition data and the translation models carry their own\n"
        "texts.\n\n"
        "| Component | Version | Declared license | Text |\n|---|---|---|---|\n" + "\n".join(rows) + "\n",
        encoding="utf-8")


def main() -> None:
    if sys.argv[1] == "--collect":
        collect()
        return
    app = Path(sys.argv[1]).resolve(strict=True)
    newest, outside = load_commands(native_files(app))
    print("components", len(components(app)), "oldest macOS", ".".join(map(str, newest)), "outside", outside)


if __name__ == "__main__":
    main()
