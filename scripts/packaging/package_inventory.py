"""What the Windows and Ubuntu packages are made of: a component list (CycloneDX 1.6) beside the licence texts.

Every program file outside the office engine is put with the component it came from. A file or licence that cannot be
placed does not disappear: it is named in the list as `ioai:unlisted`, and the installation checks fail on it.
macos_inventory.py does the same for the Mac. Not a legal review.
"""

import json
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from importlib import metadata
from pathlib import Path

import macos_inventory

ROOT = Path(__file__).resolve().parents[2]
NAME = "components.cdx.json"
_PYTHON = re.compile(r"(?i)(python3.*|lib-dynload|base_library\.zip|_[a-z0-9_]+\.pyd"
                     r"|(select|unicodedata|pyexpat|winsound)\.pyd|libpython3.*|(libcrypto|libssl|libffi|sqlite3)[-0-9x_a-z.]*\.dll)")
_MICROSOFT = re.compile(r"(?i)(vcruntime|msvcp|concrt|ucrtbase|api-ms-win|vcomp)[-0-9a-z_.]*\.dll")
_OWN = re.compile(r"(?i)(InnovativeOfficeAI|(lib)?ioai[-_]office)[^/]*")
TESSERACT = ("tesseract", "recognition")


def native_files(package: Path, engine: str) -> list[Path]:
    found = []
    for item in sorted(package.rglob("*")):
        if item.is_symlink() or not item.is_file() or engine in item.relative_to(package).parts:
            continue
        with item.open("rb") as handle:
            head = handle.read(4)
        if head == b"\x7fELF" or head[:2] == b"MZ":
            found.append(item)
    return found


def python_packages() -> dict[str, metadata.Distribution]:
    """The runtime pins that are installed here, and on Ubuntu the two bindings that its package adds."""
    found = macos_inventory.python_packages()
    lock = (ROOT / "requirements/gtk-build.lock").read_text(encoding="utf-8")
    for name in re.findall(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==", lock, re.M) if sys.platform == "linux" else ():
        try:
            found[name.lower()] = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
    return found


def python_folders(packages: Mapping[str, metadata.Distribution]) -> dict[str, str]:
    folders = {}
    for name, package in packages.items():
        for file in package.files or []:
            top = file.parts[0]
            if not top.endswith((".dist-info", ".pth")) and top not in ("..", "__pycache__"):
                folders[top if len(file.parts) > 1 else top.split(".")[0]] = name
    return folders


def owner_of(place: Path, folders: Mapping[str, str]) -> str | None:
    """`place` is relative to the package. None if nobody claims it."""
    parts = [part for part in place.parts if part != "_internal"]
    if _OWN.fullmatch(parts[0]):
        return "innovative-office-ai"
    if parts[0].lower().startswith(TESSERACT):
        return "tesseract"
    for part in (parts[0], parts[0].split(".")[0]):
        if part in folders:
            return folders[part]
    if _PYTHON.fullmatch(parts[0]):
        return "cpython"
    if _MICROSOFT.fullmatch(place.name):
        return "microsoft-visual-c-runtime"
    return None


def ubuntu_owner(name: str) -> tuple[str, str] | None:
    """The Ubuntu package of a system library that the build took along, and its version."""
    if not shutil.which("dpkg"):
        return None
    found = subprocess.run(["dpkg", "-S", f"*/{name}"], capture_output=True, text=True, check=False)  # noqa: S603, S607
    for line in found.stdout.splitlines():
        package = line.split(":", 1)[0]
        version = subprocess.run(["dpkg-query", "-W", "-f", "${Version}", package],  # noqa: S603, S607
                                 capture_output=True, text=True, check=False).stdout
        if version:
            return package, version
    return None


def document(package: Path, version: str, engine: str, office: str | None, target: str) -> dict[str, object]:
    packages = python_packages()
    folders = python_folders(packages)
    owned: dict[str, list[str]] = {}
    system: dict[str, str] = {}
    unlisted = []
    for item in native_files(package, engine):
        place = item.relative_to(package)
        owner = owner_of(place, folders)
        if owner is None and (found := ubuntu_owner(item.name)):
            owner, system[found[0]] = found
        if owner is None:
            unlisted.append(place.as_posix())
        else:
            owned.setdefault(owner, []).append(item.name)

    def part(name: str, number: str, terms: str, kind: str = "library", **more: object) -> dict[str, object]:
        return {"type": kind, "name": name, "version": number, "licenses": [{"license": {"name": terms}}], **more,
                "properties": [{"name": "ioai:native-file", "value": file}
                               for file in sorted(set(owned.get(name, [])))]}

    parts = []
    for name, found_package in sorted(packages.items()):
        try:
            terms = macos_inventory.declared(name, found_package)
        except SystemExit:
            unlisted.append(f"licence of {name}")
            terms = "see its METADATA"
        parts.append(part(name, found_package.version, terms, purl=f"pkg:pypi/{name}@{found_package.version}"))
    parts.append(part("cpython", sys.version.split()[0], "PSF-2.0", "platform"))
    parts.append(part("pyinstaller-bootloader", metadata.version("pyinstaller"),
                      "GPL-2.0-or-later with the PyInstaller bootloader exception", "application"))
    if "microsoft-visual-c-runtime" in owned:
        parts.append(part("microsoft-visual-c-runtime", "as shipped with its users",
                          "Microsoft Visual C++ Runtime terms"))
    if "tesseract" in owned:
        parts.append(part("tesseract", "see its folder", "Apache-2.0", "application"))
    for name, number in sorted(system.items()):
        text = Path("/usr/share/doc") / name / "copyright"
        if text.is_file():
            (package / "third_party_licenses/ubuntu" / name).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(text, package / "third_party_licenses/ubuntu" / name / "copyright")
        else:
            unlisted.append(f"licence of {name}")
        parts.append(part(name, number, f"see third_party_licenses/ubuntu/{name}/copyright",
                          purl=f"pkg:deb/ubuntu/{name}@{number}"))
    if office:
        parts.append(part("libreoffice", office, "MPL-2.0", "application"))
    sys.path.insert(0, str(ROOT / "scripts/diagnostics"))
    from sbom import model_components, npm_components

    lock_file = ROOT / "apps/frontend/package-lock.json"
    lock = json.loads(lock_file.read_text(encoding="utf-8"))["packages"]
    fonts = any(package.rglob("ui/assets/*.woff2"))
    parts += [found | {"licenses": [{"expression": lock[f"node_modules/{found['name']}"]["license"]}]}
              for found in npm_components(lock_file) if fonts or not str(found["name"]).startswith("@fontsource")]
    if any(package.rglob("translation-models")):
        parts += model_components()
    return {"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
            "metadata": {"component": {"type": "application", "name": f"innovative-office-ai-{target}",
                                       "version": version},
                         "properties": [{"name": "ioai:unlisted", "value": item} for item in sorted(unlisted)]},
            "components": parts}


def problems(package: Path) -> list[str]:
    """What an installed copy lacks: the list itself, a listed file, a licence, a screen, a picture or a font."""
    found = []
    try:
        listed = json.loads((package / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ["the component list"]
    found += [str(item["value"]) for item in listed["metadata"].get("properties", [])]
    found += [f"licence of {item['name']}" for item in listed["components"] if not item.get("licenses")]
    names = {item["name"] for item in listed["components"]}
    found += sorted({"django", "react", "cpython", "pywebview", "libreoffice"} - names)
    for name in ("LICENSE", "NOTICE.md", "third_party_licenses/INVENTORY.md", "_internal/ui/index.html"):
        if not (package / name).is_file():
            found.append(name)
    for pattern, least in (("_internal/ui/assets/*.png", 33), ("_internal/ui/assets/Templates-*.js", 1),
                           ("_internal/*/**/*.ttf", 50)):
        if len(list(package.glob(pattern))) < least:
            found.append(f"{pattern}: fewer than {least}")
    return found


def main() -> None:
    lacking = problems(Path(sys.argv[1]).resolve(strict=True))
    print("lacking:", lacking)
    raise SystemExit(1 if lacking else 0)


if __name__ == "__main__":
    main()
