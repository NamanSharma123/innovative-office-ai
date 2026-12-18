"""Turns build/alpha into complete offline installation media: MEDIA-MANIFEST.json (size and SHA-256 of every
component file) and Setup.ps1 beside the zips. Nothing is copied or downloaded; the zips stay where they are.

    python scripts/packaging/media/build_media.py [folder]       (default: build/alpha)
"""

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
COMPONENTS = {
    "app": "InnovativeOfficeAI-*-alpha-win64.zip",
    "engine": "InnovativeOfficeAI-engine-*-win64.zip",
    "translation": "InnovativeOfficeAI-translation-en-hi.zip",
    "assistant-lite": "InnovativeOfficeAI-assistant-lite-*.zip",
    "assistant-standard": "InnovativeOfficeAI-assistant-qwen*.zip",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest().upper()


def build(folder: Path) -> dict[str, object]:
    files = []
    for component, pattern in COMPONENTS.items():
        found = sorted(folder.glob(pattern))
        if len(found) != 1:
            raise SystemExit(f"{component}: expected exactly one file matching {pattern}, found {len(found)}")
        files.append({
            "component": component, "file": found[0].name, "bytes": found[0].stat().st_size,
            "sha256": sha256(found[0]),
        })
    manifest = {"product": "Innovative Office AI", "format": 1, "files": files}
    (folder / "MEDIA-MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    shutil.copyfile(HERE / "Setup.ps1", folder / "Setup.ps1")
    return manifest


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "alpha"
    for item in build(target)["files"]:  # type: ignore[attr-defined]
        print(f"{item['component']:20} {item['bytes']:>12}  {item['sha256']}  {item['file']}")
