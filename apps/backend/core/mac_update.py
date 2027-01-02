"""Replacing the installed Mac application with a verified update, and going back to the version before it.

Both happen after the application has been closed, in a small fixed shell script that gets every path as an argument.
The coming version must start with an empty profile, never with the person's data: before the application is closed and
again in its final place. If it does not, the version that was there is put back. The replaced version is kept, one at a
time, so that the person can return to it.

A newer version may have converted the database. The older one refuses such a database, so going back then uses the copy
made before that conversion, and the newer database is set aside, not deleted.

Limits: see core/update_install.py for the time between verification and closing. If the computer loses power between
the two renames of the script, the application is missing until `.ioai-old` beside it is renamed back.
"""

import os
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from core.signed import SignedError
from core.updates import version_tuple

CHECK_SECONDS = 120
# $1 process to wait for, $2 application, $3 coming version, $4 where the replaced one is kept or "" to remove it,
# $5 temporary folder, removed at the end, $6 database folder, $7 older database or "", $8 folder for the newer one
SCRIPT = r"""
umask 077
app=$2 coming=$3 keep=$4 work=$5 db=$6 older=$7 aside=$8
say() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $1"; }
starts() {
  program=$(/usr/libexec/PlistBuddy -c 'Print CFBundleExecutable' "$1/Contents/Info.plist") || return 1
  rm -rf "$work/profile"; mkdir -p "$work/profile" || return 1
  "$1/Contents/MacOS/$program" --check --data-dir "$work/profile" >/dev/null 2>&1 &
  check=$!; left=120
  while kill -0 $check 2>/dev/null; do
    left=$((left - 1)); [ $left -gt 0 ] || { kill -9 $check; return 1; }
    sleep 1
  done
  wait $check
}
database() {
  [ -n "$older" ] || return 0
  mkdir "$aside" || return 1
  for name in app.sqlite3-wal app.sqlite3-shm app.sqlite3; do
    [ ! -e "$db/$name" ] || mv "$db/$name" "$aside/$name" || return 1
  done
  cp "$older" "$db/app.sqlite3"
}
database_back() {
  [ -n "$older" ] && [ -d "$aside" ] || return 0
  for name in app.sqlite3 app.sqlite3-wal app.sqlite3-shm; do
    [ ! -e "$aside/$name" ] || mv -f "$aside/$name" "$db/$name"
  done
  rmdir "$aside"
}
while kill -0 "$1" 2>/dev/null; do sleep 1; done
folder=$(dirname "$app"); new="$folder/.ioai-new"; old="$folder/.ioai-old"
rm -rf "$new" "$old"
if ! mv "$coming" "$new"; then rm -rf "$new" "$work"; say "not installed, nothing changed"; exit 1; fi
if ! mv "$app" "$old"; then mv "$new" "$coming"; rm -rf "$work"; say "not installed, nothing changed"; exit 1; fi
if mv "$new" "$app" && starts "$app" && database; then
  if [ -n "$keep" ]; then
    mkdir -p "$(dirname "$keep")"; rm -rf "$keep"
    mv "$old" "$keep" || say "the replaced version could not be kept"
  fi
  rm -rf "$old" "$work"; say "installed"
else
  database_back
  if [ -e "$new" ]; then mv "$new" "$coming"; elif [ -e "$app" ]; then mv "$app" "$coming"; fi
  mv "$old" "$app"; rm -rf "$work"; say "did not start, the version before it was put back"; exit 1
fi
"""


@dataclass(frozen=True)
class Previous:
    bundle: Path
    version: str
    migrations: frozenset[str]


def environment() -> dict[str, str]:
    """Nothing of this process's own, such as the variables of the program's packager."""
    return {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()), "TMPDIR": tempfile.gettempdir(),
            "LANG": "en_US.UTF-8"}


def installed_bundle() -> Path | None:
    """The application this program runs from, if it can be replaced: not from a disk image or a source folder."""
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return None
    bundle = Path(sys.executable).resolve().parents[2]
    return bundle if replaceable(bundle) else None


def replaceable(bundle: Path) -> bool:
    return (bundle.suffix == ".app" and not str(bundle).startswith("/Volumes/")
            and "AppTranslocation" not in bundle.parts and os.access(bundle.parent, os.W_OK)
            and os.access(bundle, os.W_OK))


def describe(bundle: Path) -> dict[str, Any]:
    try:
        value = plistlib.loads((bundle / "Contents" / "Info.plist").read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException) as error:
        raise SignedError("not_installable") from error
    return value if isinstance(value, dict) else {}


def sealed(bundle: Path) -> bool:
    """Whether the bundle's own seal is whole. Who made it is known from the signed manifest, not from this."""
    try:
        done = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)],  # noqa: S603
                              check=False, capture_output=True, timeout=CHECK_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def starts(bundle: Path) -> bool:
    """Starts the program without a window, with an empty profile, and lets it end."""
    name = describe(bundle).get("CFBundleExecutable")
    if not isinstance(name, str) or "/" in name:
        return False
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        try:
            done = subprocess.run(  # noqa: S603 - the program of a verified package
                [str(bundle / "Contents" / "MacOS" / name), "--check", "--data-dir", str(Path(profile).resolve())],
                check=False, capture_output=True, timeout=CHECK_SECONDS, env=environment(), cwd="/")
        except (OSError, subprocess.SubprocessError):
            return False
    return done.returncode == 0


def unpack(archive: Path, target: Path, limit: int) -> Path:
    """The one application in the archive. `ditto` keeps its links and rights, which `zipfile` does not."""
    shutil.rmtree(target, ignore_errors=True)
    try:
        with zipfile.ZipFile(archive) as source:
            entries = source.infolist()
    except zipfile.BadZipFile as error:
        raise SignedError("not_installable") from error
    total = sum(item.file_size for item in entries)
    if total > limit:
        raise SignedError("package_too_large")
    if any(PurePosixPath(item.filename).is_absolute() or ".." in PurePosixPath(item.filename).parts
           for item in entries):
        raise SignedError("not_installable")
    target.mkdir(parents=True)
    if total > shutil.disk_usage(target).free - 512 * 1024**2:
        raise SignedError("not_enough_space")
    done = subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(target)],  # noqa: S603
                          check=False, capture_output=True, timeout=900)
    found = list(target.iterdir())
    if done.returncode or len(found) != 1 or found[0].suffix != ".app" or found[0].is_symlink():
        raise SignedError("not_installable")
    inside = found[0].resolve()
    for path in inside.rglob("*"):
        if path.is_symlink() and not path.resolve().is_relative_to(inside):
            raise SignedError("link_in_package")
    return found[0]


def check_coming(coming: Path, installed: Path, version: str) -> None:
    about = describe(coming)
    if (about.get("CFBundleIdentifier") != describe(installed).get("CFBundleIdentifier")
            or about.get("CFBundleShortVersionString") != version or not sealed(coming)):
        raise SignedError("not_installable")
    if not starts(coming):
        raise SignedError("does_not_start")


def applied_migrations(database: Path) -> frozenset[str]:
    """Which conversions this database has been through. Read only."""
    try:
        reader = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            return frozenset(row[0] for row in reader.execute("SELECT name FROM django_migrations WHERE app = 'jobs'"))
        finally:
            reader.close()
    except sqlite3.DatabaseError as error:
        raise SignedError("database_unavailable") from error


def kept_bundle(data: Path, installed: Path) -> Path:
    return data / "offline" / "previous" / installed.name


def record(data: Path, version: str) -> dict[str, Any]:
    """What going back needs to know about the version that is being replaced."""
    return {"version": version, "migrations": sorted(applied_migrations(data / "db" / "app.sqlite3"))}


def previous(data: Path, state: dict[str, Any], version: str) -> Previous | None:
    """The kept version before this one, or None."""
    installed, kept = installed_bundle(), state.get("previous")
    if installed is None or not isinstance(kept, dict) or not isinstance(kept.get("migrations"), list):
        return None
    bundle = kept_bundle(data, installed)
    try:
        about = describe(bundle)
        if version_tuple(kept.get("version")) >= version_tuple(version):
            return None
    except SignedError:
        return None
    if (about.get("CFBundleShortVersionString") != kept["version"]
            or about.get("CFBundleIdentifier") != describe(installed).get("CFBundleIdentifier")):
        return None
    return Previous(bundle, kept["version"], frozenset(str(name) for name in kept["migrations"]))


def older_database(data: Path, kept: Previous) -> Path | None:
    """The copy that the older version can open, or None if it can open the present one."""
    if applied_migrations(data / "db" / "app.sqlite3") <= kept.migrations:
        return None
    for copy in sorted((data / "db").glob("before-migration-*.sqlite3"), reverse=True):
        if applied_migrations(copy) == kept.migrations:
            return copy
    raise SignedError("no_older_database")


def arguments(process_id: int, installed: Path, coming: Path, keep: Path | None, data: Path,
              older: Path | None) -> list[str]:
    aside = data / f"database-of-newer-version-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    return ["/bin/sh", "-c", SCRIPT, "ioai-update", str(process_id), str(installed), str(coming), str(keep or ""),
            str(data / "offline" / "updates" / "unpacked"), str(data / "db"), str(older or ""), str(aside)]


def launch(command: list[str], log: Path) -> None:
    """Outlives this process, in a session of its own, with this person's rights."""
    with log.open("ab") as output:
        subprocess.Popen(  # noqa: S603 - fixed program and script; paths are separate arguments
            command, cwd="/", env=environment(), start_new_session=True, close_fds=True,
            stdin=subprocess.DEVNULL, stdout=output, stderr=output)
