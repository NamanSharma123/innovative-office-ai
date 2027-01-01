"""Installing a kept update (TEST-UPD). Keys are made for the test and discarded; no installed program is touched."""

import base64
import contextlib
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
from rest_framework.test import APIRequestFactory
from test_offline_import import PUBLIC, refused, sealed

from core import document_views, offline, signed, update_install
from core.offline_views import OfflineImportView

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def trusted(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(signed, "TRUSTED_KEYS", {"test": PUBLIC})
    monkeypatch.setattr(update_install, "_scheduled", None)
    monkeypatch.setattr(update_install, "elevated", lambda: False)
    yield


def archive(names: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for name, content in names.items():
            target.writestr(name, content)
    return buffer.getvalue()


PROGRAM = {"pkg/SHA256SUMS.txt": b"", "pkg/app/InnovativeOfficeAI.exe": b"MZ"}


def kept(data: Path, folder: Path, content: bytes, sequence: int = 3, name: str = "release.zip") -> None:
    (folder / "files").mkdir(parents=True)
    (folder / "files" / name).write_bytes(content)
    manifest = sealed(folder / "u.ioaimanifest", "update", {
        "product": "innovative-office-ai", "version": "9.0.0", "sequence": sequence, "min_version": "0.0.0",
        "files": [{"name": name, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}],
    })
    offline.import_update(data, manifest, "0.1.0")


def test_a_kept_update_is_checked_again_before_use(tmp_path: Path) -> None:
    """TEST-UPD-01: changed files, a swapped older manifest and an already-installed version are refused."""
    data = tmp_path / "data"
    assert refused(lambda: update_install.ready_update(data, "0.1.0")) == "no_update"
    kept(data, tmp_path / "a", archive(PROGRAM), sequence=3)
    stored = data / "offline" / "updates" / "update.ioaimanifest"
    older = stored.read_bytes()
    kept(data, tmp_path / "b", archive(PROGRAM), sequence=4)
    assert update_install.ready_update(data, "0.1.0").sequence == 4
    assert refused(lambda: update_install.ready_update(data, "9.0.0")) == "not_newer"
    newest = stored.read_bytes()
    stored.write_bytes(older)
    assert refused(lambda: update_install.ready_update(data, "0.1.0")) == "not_newer"
    stored.write_bytes(newest)
    (data / "offline" / "updates" / "files" / "release.zip").write_bytes(b"changed")
    assert refused(lambda: update_install.ready_update(data, "0.1.0")) == "files_differ"


def test_only_a_program_package_is_unpacked(tmp_path: Path) -> None:
    """TEST-UPD-02: other content is refused and leaves nothing; ".." names stay inside the folder."""
    source, target = tmp_path / "a.zip", tmp_path / "out" / "unpacked"
    for content in (b"not a zip", archive({"readme.txt": b"x"})):
        source.write_bytes(content)
        assert refused(lambda: update_install.unpack(source, target)) == "not_installable"
        assert not target.exists()
    source.write_bytes(archive({**PROGRAM, "pkg/../../escape.txt": b"x"}))
    refused_or_inside = None
    with contextlib.suppress(signed.SignedError):
        refused_or_inside = update_install.unpack(source, target)
    assert not (tmp_path / "escape.txt").exists() and not (tmp_path / "out" / "escape.txt").exists()
    assert refused_or_inside is None or refused_or_inside.is_relative_to(target)


def test_scheduling_needs_an_installed_copy_and_a_trusted_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TEST-UPD-03"""
    data, root = tmp_path / "data", tmp_path / "it's installed"
    kept(data, tmp_path / "a", archive(PROGRAM))
    started: list[str] = []
    assert refused(lambda: update_install.schedule(data, "0.1.0", launcher=started.append)) == "not_installed_copy"
    monkeypatch.setattr(update_install, "installed_root", lambda: root)
    monkeypatch.setattr(signed, "TRUSTED_KEYS", {})
    assert refused(lambda: update_install.schedule(data, "0.1.0", launcher=started.append)) == "unknown_key"
    monkeypatch.setattr(signed, "TRUSTED_KEYS", {"test": PUBLIC})
    monkeypatch.setattr(update_install, "elevated", lambda: True)
    assert refused(lambda: update_install.schedule(data, "0.1.0", launcher=started.append)) == "elevated"
    monkeypatch.setattr(update_install, "elevated", lambda: False)
    state = data / "offline" / "state.json"
    good = state.read_bytes()
    state.write_text('{"update_sequence": "x"}', encoding="utf-8")
    assert refused(lambda: update_install.schedule(data, "0.1.0", launcher=started.append)) == "malformed"
    state.write_bytes(good)
    assert update_install.schedule(data, "0.1.0", launcher=started.append) == "9.0.0"
    assert update_install.schedule(data, "0.1.0", launcher=started.append) == "9.0.0"
    assert len(started) == 1 and "Wait-Process" in started[0]
    # The installer of the current copy runs, never one from the package, and the apostrophe stays inside quotes.
    assert str(root / "Install.ps1").replace("'", "''") in started[0]
    assert "it's installed" not in started[0]


def installer(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the repository's own installer on temporary folders
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",  # noqa: S607
         str(ROOT / "scripts" / "packaging" / "alpha" / "Install.ps1"), *arguments],
        capture_output=True, text=True, timeout=120, check=False,
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows installer")
def test_an_interrupted_upgrade_is_put_right(tmp_path: Path) -> None:
    """TEST-UPD-04: the real installer restores the old copy, then upgrades; a tampered package changes nothing."""
    package = tmp_path / "package"
    (package / "app").mkdir(parents=True)
    (package / "app" / "new.txt").write_bytes(b"new")
    digest = hashlib.sha256(b"new").hexdigest()
    (package / "SHA256SUMS.txt").write_bytes(f"{digest}  app/new.txt\n".encode())
    target, aside = tmp_path / "installed", tmp_path / "installed.previous"
    (aside / "app").mkdir(parents=True)
    (aside / "app" / "old.txt").write_bytes(b"old")
    (aside / ".ioai-installed").write_text("Innovative Office AI internal alpha", encoding="utf-8")
    (target / "app").mkdir(parents=True)  # the unfinished copy: no marker
    (target / "app" / "half.txt").write_bytes(b"half")

    (package / "app" / "new.txt").write_bytes(b"bad")
    tampered = installer("-Source", str(package), "-Target", str(target), "-Upgrade", "-NoShortcut")
    assert tampered.returncode != 0
    assert (target / "app" / "old.txt").read_bytes() == b"old" and not (target / "app" / "half.txt").exists()
    assert not aside.exists()

    (package / "app" / "new.txt").write_bytes(b"new")
    done = installer("-Source", str(package), "-Target", str(target), "-Upgrade", "-NoShortcut")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (target / "app" / "new.txt").read_bytes() == b"new" and not (target / "app" / "old.txt").exists()
    assert (target / ".ioai-installed").is_file() and not aside.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows installer")
def test_recovery_and_cleanup_never_delete_other_files(tmp_path: Path) -> None:
    """TEST-UPD-06: user files stop an automatic repair; an unrecognised old copy stops it and is never lost;
    a recognised leftover old copy is cleared and does not block."""
    package = tmp_path / "package"
    (package / "app").mkdir(parents=True)
    (package / "app" / "new.txt").write_bytes(b"new")
    (package / "SHA256SUMS.txt").write_bytes(f"{hashlib.sha256(b'new').hexdigest()}  app/new.txt\n".encode())
    target, aside = tmp_path / "installed [1]", tmp_path / "installed [1].previous"
    for folder in (target, aside):
        folder.mkdir()
    (aside / ".ioai-installed").write_text("Innovative Office AI internal alpha", encoding="utf-8")
    (target / "my letter.txt").write_bytes(b"mine")
    arguments = ("-Source", str(package), "-Target", str(target), "-Upgrade", "-NoShortcut")
    assert installer(*arguments).returncode != 0
    assert (target / "my letter.txt").read_bytes() == b"mine" and aside.is_dir()

    # A finished installation beside a half-removed old copy that holds a user's file.
    (target / "my letter.txt").unlink()
    (target / ".ioai-installed").write_text("Innovative Office AI internal alpha", encoding="utf-8")
    (aside / ".ioai-installed").unlink()
    (aside / "notes.txt").write_bytes(b"keep")
    # Since the installer refuses an unrecognised old copy, it stops and touches nothing.
    refused = installer(*arguments)
    assert refused.returncode != 0
    assert "Unrecognized previous copy" in refused.stdout + refused.stderr
    assert (aside / "notes.txt").read_bytes() == b"keep"
    assert not (target / "app" / "new.txt").exists()

    # A recognised leftover (it carries our marker) is cleared and the installation goes ahead.
    (aside / "notes.txt").unlink()
    (aside / ".ioai-installed").write_text("Innovative Office AI internal alpha", encoding="utf-8")
    done = installer(*arguments)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (target / "app" / "new.txt").read_bytes() == b"new"


def test_no_new_update_is_imported_while_one_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-UPD-07"""
    monkeypatch.setattr(update_install, "_scheduled", "9.0.0")
    monkeypatch.setattr(document_views, "signed_picker", lambda: pytest.fail("no dialog may open"))
    request = APIRequestFactory().post("/", {"kind": "update"}, format="json")
    view = OfflineImportView.as_view(authentication_classes=[], permission_classes=[])
    assert view(request).status_code == 422


def test_build_accepts_public_keys_only(tmp_path: Path) -> None:
    """TEST-UPD-05"""
    sys.path.insert(0, str(ROOT / "scripts" / "packaging"))
    try:
        import build_alpha
    finally:
        sys.path.pop(0)
    source = tmp_path / "keys.json"
    throwaway = Ed25519PrivateKey.generate()
    public = throwaway.public_key()
    pem = public.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
    source.write_text(json.dumps({"k": pem}), encoding="utf-8")
    expected = base64.b64encode(public.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    assert json.loads(build_alpha.trusted_keys(source)) == {"k": expected}
    # Neither a bare private seed (32 bytes, like a public key) nor a private PEM may get in.
    seed = base64.b64encode(throwaway.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())).decode()
    private = throwaway.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    for bad in ("{}", "[]", json.dumps({"k": seed}), json.dumps({"k": expected}), json.dumps({"k": private})):
        source.write_text(bad, encoding="utf-8")
        with pytest.raises((SystemExit, ValueError)):
            build_alpha.trusted_keys(source)
