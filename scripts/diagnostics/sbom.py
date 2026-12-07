"""A CycloneDX 1.6 component list built from the pinned lock files, using only the standard library.

Usage: python -I scripts/diagnostics/sbom.py OUTPUT.json
Covers declared Python runtime pins, npm production packages and the translation models. It does NOT cover LibreOffice, the Python
interpreter, WebView2, native libraries inside wheels, or licenses (see docs/dependencies/python-inventory.md).
It is not a substitute for the approved cyclonedx-bom tool, which is not installed.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^ ;\\]+)((?:.*\\\n)*.*)", re.M)
HASH = re.compile(r"--hash=sha256:([0-9a-f]{64})")


def python_components(lock: Path) -> list[dict[str, object]]:
    found = []
    for name, version, rest in PIN.findall(lock.read_text(encoding="utf-8")):
        found.append({
            "type": "library", "name": name.lower(), "version": version, "purl": f"pkg:pypi/{name.lower()}@{version}",
            "properties": [{"name": "ioai:allowed-sha256-count", "value": str(len(HASH.findall(rest)))}],
        })
    return found


def npm_components(lock: Path) -> list[dict[str, object]]:
    """Production dependencies only: build and test tools do not ship."""
    found = {}
    for location, entry in json.loads(lock.read_text(encoding="utf-8"))["packages"].items():
        if not location or entry.get("dev") or entry.get("devOptional"):
            continue
        name = location.rsplit("node_modules/", 1)[1]
        version = entry["version"]
        purl = f"pkg:npm/{name.replace('@', '%40')}@{version}"
        found[purl] = {"type": "library", "name": name, "version": version, "purl": purl}
    return [found[key] for key in sorted(found)]


def model_components() -> list[dict[str, object]]:
    """The optional translation add-on: each pinned model file with its hash (docs/adr/0007-offline-translation.md)."""
    sys.path.insert(0, str(ROOT / "apps/backend"))
    from engine.translate import MODELS

    releases = {"en-hi": "eng-hin opus+bt-2021-04-10", "hi-en": "hi-en opus-2019-12-18"}
    return [
        {
            "type": "machine-learning-model", "name": f"opus-mt-{direction}", "version": releases[direction],
            "scope": "optional", "licenses": [{"license": {"id": "CC-BY-4.0"}}],
            "components": [
                {"type": "file", "name": name, "hashes": [{"alg": "SHA-256", "content": digest}]}
                for name, digest in files.items()
            ],
        }
        for direction, files in MODELS.items()
    ]


def build() -> dict[str, object]:
    components = python_components(ROOT / "requirements/runtime.lock") + npm_components(
        ROOT / "apps/frontend/package-lock.json"
    ) + model_components()
    return {
        "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
        "metadata": {"component": {"type": "application", "name": "innovative-office-ai", "version": "0.1.0"}},
        "components": components,
    }


if __name__ == "__main__":
    document = build()
    Path(sys.argv[1]).write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(document['components'])} components")  # type: ignore[arg-type]
