"""Installing an update on a Mac and going back (TEST-UPD-10 and later).

Small made-up applications in a temporary folder, sealed by the real `codesign` and replaced by the real script. Keys
are made for the test and discarded; no installed application is touched. scripts/qa/macos_update_cycle.py does the same
with two real builds.
"""

import hashlib
import json
import plistlib
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from test_offline_import import PUBLIC, refused, sealed

from core import mac_update, offline, signed, update_install
from core.updates import verify_manifest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="NOT RUN: macOS only")
NAME = "Office.app"


def bundle(path: Path, version: str, ends: int = 0, identifier: str = "test.office") -> Path:
    """Its program writes where it was started, and ends as asked."""
    (path / "Contents" / "MacOS").mkdir(parents=True)
    (path / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": identifier, "CFBundleExecutable": "Office", "CFBundleShortVersionString": version,
        "CFBundlePackageType": "APPL"}))
    program = path / "Contents" / "MacOS" / "Office"
    program.write_text(f'#!/bin/sh\n[ "$1 $2" = "--check --data-dir" ] && [ -d "$3" ] || exit 9\nexit {ends}\n')
    program.chmod(0o755)
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(path)], check=True, capture_output=True)  # noqa: S603
    return path


def database(path: Path, *names: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with sqlite3.connect(path) as writer:
        writer.execute("CREATE TABLE django_migrations (app TEXT, name TEXT)")
        writer.executemany("INSERT INTO django_migrations VALUES ('jobs', ?)", [(name,) for name in names])
    writer.close()


def version_of(path: Path) -> str:
    return str(plistlib.loads((path / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"])


def ended() -> int:
    """The number of a process that has ended, as the closed application."""
    with subprocess.Popen(["/usr/bin/true"]) as process:
        process.wait()
    return process.pid


def run(command: list[str], log: Path) -> int:
    command[4] = str(ended())
    with log.open("ab") as output:
        return subprocess.run(command, check=False, timeout=60, stdout=output, stderr=output,  # noqa: S603
                              env=mac_update.environment(), cwd="/").returncode


class Computer:
    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.folder, self.data = folder, folder / "it's my data"
        self.data.mkdir(parents=True)
        self.app = bundle(folder / "Applications" / NAME, "0.1.0")
        database(self.data / "db" / "app.sqlite3", "0001", "0002")
        self.codes: list[int] = []
        monkeypatch.setattr(signed, "TRUSTED_KEYS", {"test": PUBLIC})
        monkeypatch.setattr(update_install, "installed_root", lambda: self.app)
        monkeypatch.setattr(mac_update, "installed_bundle", lambda: self.app)
        self.monkeypatch = monkeypatch
        self.restart()

    def restart(self) -> None:
        self.monkeypatch.setattr(update_install, "_scheduled", None)
        self.monkeypatch.setattr(update_install, "_going_back", False)

    def keep(self, coming: Path, version: str = "0.2.0", sequence: int = 1) -> None:
        folder = self.folder / f"media-{sequence}"
        (folder / "files").mkdir(parents=True)
        archive = folder / "files" / "release.zip"
        subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(coming), str(archive)], check=True)  # noqa: S603
        content = archive.read_bytes()
        offline.import_update(self.data, sealed(folder / "u.ioaimanifest", "update", {
            "product": "innovative-office-ai", "version": version, "sequence": sequence, "min_version": "0.0.0",
            "notes": "Faster.\nSmaller.",
            "files": [{"name": "release.zip", "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}],
        }), "0.1.0")

    def start(self, command: list[str], log: Path) -> None:
        self.codes.append(run(command, log))

    def update(self) -> str:
        return update_install.schedule(self.data, "0.1.0", mac_launcher=self.start)

    def log(self) -> str:
        return (self.data / "offline" / "update.log").read_text()


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Computer:
    return Computer(tmp_path, monkeypatch)


def test_an_update_is_installed_and_the_old_version_returns(computer: Computer) -> None:
    (computer.data / "settings.json").write_text('{"theme": "dark"}')
    computer.keep(bundle(computer.folder / "build" / NAME, "0.2.0"))
    assert offline.staged_update(computer.data) | {"size": 0} == {  # type: ignore[operator]
        "version": "0.2.0", "size": 0, "notes": "Faster.\nSmaller."}
    assert computer.update() == "0.2.0" and computer.codes == [0], computer.log()
    assert version_of(computer.app) == "0.2.0" and mac_update.sealed(computer.app)
    assert not (computer.data / "offline" / "updates" / "unpacked").exists()
    computer.restart()
    assert update_install.previous_version(computer.data, "0.2.0") == "0.1.0"
    assert update_install.go_back(computer.data, "0.2.0", mac_launcher=computer.start) == "0.1.0"
    assert update_install.going_back() and computer.codes == [0, 0], computer.log()
    assert version_of(computer.app) == "0.1.0" and mac_update.sealed(computer.app)
    assert update_install.previous_version(computer.data, "0.1.0") is None
    assert [path.name for path in computer.app.parent.iterdir()] == [NAME]
    assert json.loads((computer.data / "settings.json").read_text()) == {"theme": "dark"}


def test_going_back_uses_the_database_from_before_the_conversion(computer: Computer) -> None:
    computer.keep(bundle(computer.folder / "build" / NAME, "0.2.0"))
    computer.update()
    computer.restart()
    place = computer.data / "db"
    (place / "app.sqlite3").rename(place / "before-migration-20270101T000000Z.sqlite3")
    database(place / "app.sqlite3", "0001", "0002", "0003")
    update_install.go_back(computer.data, "0.2.0", mac_launcher=computer.start)
    assert computer.codes == [0, 0], computer.log()
    assert mac_update.applied_migrations(place / "app.sqlite3") == {"0001", "0002"}
    (aside,) = computer.data.glob("database-of-newer-version-*")
    assert mac_update.applied_migrations(aside / "app.sqlite3") == {"0001", "0002", "0003"}
    assert (place / "before-migration-20270101T000000Z.sqlite3").is_file()


def test_going_back_is_refused_without_an_older_database(computer: Computer) -> None:
    computer.keep(bundle(computer.folder / "build" / NAME, "0.2.0"))
    computer.update()
    computer.restart()
    database(computer.data / "db" / "app.sqlite3", "0001", "0002", "0003")
    assert refused(lambda: update_install.go_back(computer.data, "0.2.0", mac_launcher=computer.start)) \
        == "no_older_database"
    assert computer.codes == [0] and version_of(computer.app) == "0.2.0"


def test_a_version_that_does_not_start_is_never_installed(computer: Computer) -> None:
    computer.keep(bundle(computer.folder / "build" / NAME, "0.2.0", ends=3))
    assert refused(computer.update) == "does_not_start"
    assert not computer.codes and version_of(computer.app) == "0.1.0"
    assert not (computer.data / "offline" / "updates" / "unpacked").exists()


def test_the_old_version_is_put_back_if_the_new_one_fails_in_its_place(
        computer: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    computer.keep(bundle(computer.folder / "build" / NAME, "0.2.0", ends=3))
    monkeypatch.setattr(mac_update, "starts", lambda _: True)
    computer.update()
    assert computer.codes == [1] and "put back" in computer.log()
    assert version_of(computer.app) == "0.1.0" and mac_update.sealed(computer.app)
    assert [path.name for path in computer.app.parent.iterdir()] == [NAME]
    computer.restart()
    assert update_install.previous_version(computer.data, "0.1.0") is None


def test_a_different_or_changed_application_is_refused(computer: Computer) -> None:
    other = bundle(computer.folder / "other" / NAME, "0.2.0", identifier="test.other")
    wrong = bundle(computer.folder / "wrong" / NAME, "0.3.0")
    changed = bundle(computer.folder / "changed" / NAME, "0.2.0")
    (changed / "Contents" / "added.txt").write_text("x")
    for sequence, coming in enumerate((other, wrong, changed), 1):
        computer.keep(coming, sequence=sequence)
        assert refused(computer.update) == "not_installable"
    assert not computer.codes


def test_a_link_out_of_the_application_is_refused(computer: Computer) -> None:
    coming = bundle(computer.folder / "build" / NAME, "0.2.0")
    (coming / "Contents" / "out").symlink_to("/etc")
    computer.keep(coming)
    assert refused(computer.update) == "link_in_package"


def test_only_an_installed_application_can_be_replaced(computer: Computer) -> None:
    assert mac_update.replaceable(computer.app)
    assert not mac_update.replaceable(Path("/Volumes/Innovative Office AI/Office.app"))
    assert not mac_update.replaceable(Path("/private/var/folders/x/AppTranslocation/1/d/Office.app"))
    assert not mac_update.replaceable(computer.data)


@pytest.mark.parametrize("notes", [1, "x" * 4001, "a\x1b[31m", "a\u202eb"])
def test_notes_are_short_plain_text(tmp_path: Path, notes: object, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(signed, "TRUSTED_KEYS", {"test": PUBLIC})
    source = sealed(tmp_path / "u.ioaimanifest", "update", {
        "product": "innovative-office-ai", "version": "9.0.0", "sequence": 1, "min_version": "0.0.0", "notes": notes,
        "files": [{"name": "a.zip", "size": 1, "sha256": "0" * 64}]})
    assert refused(lambda: verify_manifest(source.read_bytes(), kind="update", installed_version="0.1.0",
                                           highest_sequence=0)) == "malformed"
