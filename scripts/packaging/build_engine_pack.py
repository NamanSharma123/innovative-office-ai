"""Builds the editor component package: a copy of a tested LibreOffice with its installer. Nothing is uploaded.

    .venv\\Scripts\\python.exe scripts\\packaging\\build_engine_pack.py [--from "C:\\Program Files\\LibreOffice"]

Output: build/alpha/InnovativeOfficeAI-engine-<version>-win64.zip. NOT cleared for distribution: LibreOffice's licence
obligations (MPL-2.0 and others) need review, and a copy of an installed LibreOffice may rely on Microsoft runtime files
that a clean computer does not have (not yet tested).
"""

import argparse
import hashlib
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build" / "alpha"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "apps" / "backend"))

from engine.detect import TESTED_RELEASES, file_version  # noqa: E402

# Program stubs of Python's packaging tools. Nothing uses them, and each would need its own firewall rules.
_LEFT_OUT = ("/lib/pip/", "/lib/setuptools/")
NOTICE = (
    "LibreOffice is Copyright The Document Foundation and contributors, and is licensed mainly under the Mozilla\n"
    "Public License 2.0, with parts under other licences. Its licence texts are in LibreOffice/LICENSE.html and\n"
    "beside it.\n"
    "Source code for this version is published by The Document Foundation: https://www.libreoffice.org/download/\n"
    "The files are unchanged, except that the program stubs of Python's pip and setuptools are left out.\n"
    "Innovative Office AI is not affiliated with or endorsed by The Document Foundation.\n"
)


def wanted(relative: str) -> bool:
    return not (relative.lower().endswith(".exe") and any(part in f"/{relative.lower()}" for part in _LEFT_OUT))


def main() -> int:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--from", dest="source", type=Path, default=Path(r"C:\Program Files\LibreOffice"))
    source = options.parse_args().source.resolve()
    number = file_version(source / "program" / "soffice.exe")
    if number is None or number[:3] not in TESTED_RELEASES:
        raise SystemExit(f"{source} is not a tested LibreOffice release ({sorted(TESTED_RELEASES)})")
    release = ".".join(str(part) for part in number[:3])
    BUILD.mkdir(parents=True, exist_ok=True)
    archive = BUILD / f"InnovativeOfficeAI-engine-{release}-win64.zip"
    sums = []
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        for path in sorted(source.rglob("*")):
            if path.is_symlink() or path.is_junction():
                raise SystemExit(f"link in the source: {path}")
            relative = path.relative_to(source).as_posix()
            if not path.is_file() or not wanted(relative):
                continue
            content = path.read_bytes()
            sums.append(f"{hashlib.sha256(content).hexdigest()}  LibreOffice/{relative}")
            target.writestr(f"LibreOffice/{relative}", content)
        firewall = (ROOT / "scripts" / "security" / "firewall" / "IoaiEngineFirewall.ps1").read_bytes()
        target.writestr("IoaiEngineFirewall.ps1", firewall)
        # The installer refuses any other firewall script than this one.
        installer = (HERE / "engine" / "Install-Engine.ps1").read_bytes()
        pinned = installer.replace(b"__FIREWALL_SHA256__", hashlib.sha256(firewall).hexdigest().upper().encode())
        target.writestr("Install-Engine.ps1", pinned)
        target.writestr("NOTICE-ENGINE.txt", NOTICE)
        target.writestr("SHA256SUMS.txt", "".join(f"{line}\n" for line in sums))
    with archive.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    print(f"engine pack {archive.stat().st_size / 1e6:.1f} MB, {len(sums)} files, sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
