"""End-to-end offline update of an INSTALLED copy. Developer tool; never packaged.

    .venv-packaging\\Scripts\\python.exe scripts\\qa\\installed_update_check.py <new empty folder on a data drive>

Builds the package with a throwaway public key (the private key exists only in this process), signs the same release as
update "0.2.0", installs it, imports and schedules the update in the real window, closes it and checks that the program
was replaced. The build folder is left holding the keyed build: run build_alpha.py again afterwards.
"""

import base64
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build" / "alpha"


def main() -> int:
    work = Path(sys.argv[1]).resolve()
    if work.exists() and any(work.iterdir()):
        raise SystemExit("the work folder must be new or empty")
    work.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    keys = work / "test-public-keys.json"
    keys.write_text(json.dumps({"throwaway": public.decode()}), encoding="utf-8")
    subprocess.run(  # noqa: S603 - our own build script
        [sys.executable, str(ROOT / "scripts" / "packaging" / "build_alpha.py"), "--trusted-keys", str(keys)],
        check=True,
    )
    archive = next(BUILD.glob("InnovativeOfficeAI-*-alpha-win64.zip"))
    update = work / "update"
    (update / "files").mkdir(parents=True)
    shutil.copyfile(archive, update / "files" / archive.name)
    with archive.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    payload = json.dumps({
        "product": "innovative-office-ai", "version": "0.2.0", "sequence": 1, "min_version": "0.1.0",
        "files": [{"name": archive.name, "size": archive.stat().st_size, "sha256": digest}],
    }).encode()
    message = b"innovative-office-ai:update:v1\n" + payload
    (update / "test.ioaimanifest").write_text(json.dumps({
        "format": 1, "key_id": "throwaway", "payload": base64.b64encode(payload).decode(),
        "signature": base64.b64encode(key.sign(message)).decode(),
    }), encoding="utf-8")
    del key
    with zipfile.ZipFile(archive) as source:
        source.extractall(work / "unzipped")  # noqa: S202 - built a moment ago by this script
    return subprocess.run(  # noqa: S603
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",  # noqa: S607
         str(Path(__file__).with_suffix(".ps1")), "-Work", str(work)],
        check=False,
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
