"""Updates one real Mac build to another and goes back, in a disposable folder.

    PYTHONPATH=apps/backend:apps/desktop .venv/bin/python scripts/qa/macos_update_cycle.py <older .app> <newer .app>

Both are copied first (shared blocks, hardly any space) and never changed. The copy of the newer one is given the
version 0.2.0 and sealed again, because both builds may say 0.1.0. The signing key is made here and thrown away. The
product's own functions prepare everything and its own script replaces the application; only "the application was
closed" is played by another process, because a packaged build trusts no key. Needs about 3 GB and about two minutes.
"""

import base64
import hashlib
import json
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from core import mac_update, offline, signed, update_install

NAME = "Innovative Office AI.app"
CHOICES = {"theme": "dark", "autosave_minutes": 7}
failures = 0


def check(name: str, good: bool, more: object = "") -> None:
    global failures
    failures += not good
    print("PASS" if good else "FAIL", name, "" if good else more, flush=True)


def told(bundle: Path) -> str:
    return str(mac_update.describe(bundle)["CFBundleShortVersionString"])


def program(bundle: Path) -> str:
    path = bundle / "Contents/MacOS/Innovative Office AI"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def opens(bundle: Path, data: Path) -> bool:
    """The installed program with this person's own folder."""
    done = subprocess.run([str(bundle / "Contents/MacOS/Innovative Office AI"), "--check",  # noqa: S603
                           "--data-dir", str(data)], check=False, capture_output=True, text=True, timeout=120,
                          env=mac_update.environment(), cwd="/")
    return done.returncode == 0 and '"ready": true' in done.stdout


def closes_and_waits(closing: subprocess.Popen[bytes], data: Path, sentence: str) -> bool:
    log = data / "offline" / update_install.LOG_NAME
    before = log.read_text() if log.is_file() else ""
    time.sleep(2)
    untouched = (log.read_text() if log.is_file() else "") == before
    closing.terminate()
    closing.wait()
    for _ in range(120):
        if log.is_file() and len(log.read_text()) > len(before):
            return untouched and sentence in log.read_text()[len(before):]
        time.sleep(1)
    return False


def main() -> int:
    older, newer = (Path(value).resolve(strict=True) for value in sys.argv[1:3])
    key = Ed25519PrivateKey.generate()
    signed.TRUSTED_KEYS = {"test": key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)}
    with tempfile.TemporaryDirectory(prefix="ioai-update-") as raw:
        work = Path(raw).resolve()
        app, data, media = work / "Applications" / NAME, work / "profile", work / "media"
        coming = work / "build" / NAME
        for folder in (app.parent, coming.parent, media / "files"):
            folder.mkdir(parents=True)
        data.mkdir(mode=0o700)
        subprocess.run(["/bin/cp", "-cR", str(older), str(app)], check=True)  # noqa: S603
        subprocess.run(["/bin/cp", "-cR", str(newer), str(coming)], check=True)  # noqa: S603
        information = coming / "Contents/Info.plist"
        about = plistlib.loads(information.read_bytes())
        about["CFBundleShortVersionString"] = about["CFBundleVersion"] = "0.2.0"
        information.write_bytes(plistlib.dumps(about))
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(coming)], check=True,  # noqa: S603
                       capture_output=True)
        old_program, new_program, first = program(app), program(coming), told(app)
        check("the two builds are different programs", old_program != new_program)

        check("the older build opens this person's folder", opens(app, data))
        (data / "settings.json").write_text(json.dumps(CHOICES))
        documents = {work / "Documents/letter.docx": b"a letter of this person", data / "mine/notes.txt": b"notes"}
        for path, content in documents.items():
            path.parent.mkdir()
            path.write_bytes(content)

        def kept(when: str) -> None:
            found = json.loads((data / "settings.json").read_text())
            check(f"settings stay {when}", found | CHOICES == found, found)
            check(f"documents stay {when}", all(path.read_bytes() == content for path, content in documents.items()))

        archive = media / "files/release.zip"
        subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(coming), str(archive)], check=True)  # noqa: S603
        with archive.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        payload = json.dumps({
            "product": "innovative-office-ai", "version": "0.2.0", "sequence": 1, "min_version": "0.0.0",
            "notes": "A test update.", "files": [
                {"name": archive.name, "size": archive.stat().st_size, "sha256": digest}]}).encode()
        manifest = media / "update.ioaimanifest"
        manifest.write_bytes(signed_document(key, "update", payload))
        offline.import_update(data, manifest, first)
        shutil.rmtree(media)
        shutil.rmtree(coming.parent)
        shown = offline.staged_update(data) or {}
        check("the update says what it is before it is installed",
              shown.get("version") == "0.2.0" and shown.get("size", 0) > 10**8
              and shown.get("notes") == "A test update.", shown)

        mac_update.installed_bundle = lambda: app  # type: ignore[assignment]
        update_install.installed_root = lambda: app
        for step, sentence in (("update", "installed"), ("back", "installed")):
            update_install._scheduled = None
            with subprocess.Popen(["/bin/sleep", "600"]) as closing:
                def start(command: list[str], log: Path, pid: int = closing.pid) -> None:
                    mac_update.launch([*command[:4], str(pid), *command[5:]], log)

                begun = time.monotonic()
                if step == "update":
                    version = update_install.schedule(data, first, mac_launcher=start)
                else:
                    version = update_install.go_back(data, "0.2.0", mac_launcher=start)
                print(f"prepared {version} in {time.monotonic() - begun:.1f} s", flush=True)
                check(f"{step}: nothing happens before the application is closed, then it is replaced",
                      closes_and_waits(closing, data, sentence), (data / "offline/update.log").read_text())
            wanted = ("0.2.0", new_program) if step == "update" else (first, old_program)
            check(f"{step}: version {version} is installed", (told(app), program(app)) == wanted, told(app))
            check(f"{step}: its seal is whole", mac_update.sealed(app))
            check(f"{step}: it opens this person's folder", opens(app, data))
            check(f"{step}: nothing else is left beside it", [item.name for item in app.parent.iterdir()] == [NAME])
            kept(f"after {step}")
            if step == "update":
                check("the replaced version is offered", update_install.previous_version(data, "0.2.0") == first)
    print("failures:", failures)
    return 1 if failures else 0


def signed_document(key: Ed25519PrivateKey, kind: str, payload: bytes) -> bytes:
    """As the vendor's tool writes it; see core/signed.py."""
    return json.dumps({"format": 1, "key_id": "test", "payload": base64.b64encode(payload).decode(),
                       "signature": base64.b64encode(key.sign(signed.message(kind, payload))).decode()}).encode()


if __name__ == "__main__":
    sys.exit(main())
