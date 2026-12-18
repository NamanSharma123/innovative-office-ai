"""Assembles the collaborator firewall-acceptance package (copies only; nothing is installed or changed).

    python scripts/qa/collaborator/build_package.py <output folder>

The folder gets the engine zip and the application zip from build/alpha (hash-checked against MEDIA-MANIFEST.json),
the acceptance scripts, HANDOVER.md and SHA256SUMS.txt for every file.
"""

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
BUILD = ROOT / "build" / "alpha"
SCRIPTS = [
    HERE / "Run-FirewallAcceptance.ps1", HERE / "Start-Canary.ps1", HERE / "HANDOVER.md",
    ROOT / "scripts/security/firewall/Test-EditorProtection.ps1", ROOT / "scripts/qa/vm/Test-VmReadiness.ps1",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest().upper()


def main(output: Path) -> None:
    if output.exists() and any(output.iterdir()):
        raise SystemExit(f"{output} is not empty; choose a new folder")
    manifest = json.loads((BUILD / "MEDIA-MANIFEST.json").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=True)
    for entry in manifest["files"]:
        if entry["component"] not in ("engine", "app"):
            continue
        source = BUILD / entry["file"]
        if sha256(source) != entry["sha256"]:
            raise SystemExit(f"{source.name} does not match MEDIA-MANIFEST.json; rebuild the media first")
        shutil.copyfile(source, output / source.name)
    for script in SCRIPTS:
        shutil.copyfile(script, output / script.name)
    lines = [f"{sha256(path)}  {path.name}" for path in sorted(output.iterdir()) if path.name != "SHA256SUMS.txt"]
    (output / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
