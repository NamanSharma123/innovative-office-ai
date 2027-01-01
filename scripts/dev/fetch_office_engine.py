"""Developer and build step, needs the internet: gets the office engine for Linux and builds the editor's library.

    python scripts/dev/fetch_office_engine.py <new or earlier output folder> [--engine-only]

Makes <folder>/office-engine and, on Linux with g++, <folder>/libioai-office.so. LibreOffice 26.8.3 is the same version
as on the Mac, from The Document Foundation's own archive, unchanged. Every download must match its pinned SHA-256. The
product never runs this and never downloads anything.
"""

import hashlib
import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "backend"))

from engine import linux_bundle  # noqa: E402

ARCHIVE = ("https://download.documentfoundation.org/libreoffice/stable/26.8.3/deb/x86_64/"
           "LibreOffice_26.8.3_Linux_x86-64_deb.tar.gz",
           "e7cd3538e85818ff9dd9bb65386769fde927011242aace5a144989f4000dcabf")
_PUBLISHER = "https://download.documentfoundation.org/libreoffice/"
# Mirrors that the publisher itself sends downloads to. It refuses some of GitHub's computers now and then.
MIRRORS = ("https://ftp.osuosl.org/pub/tdf/libreoffice/", "https://ftp.gwdg.de/pub/tdf/libreoffice/",
           "https://ftp.halifax.rwth-aachen.de/tdf/libreoffice/")
_CORE = "https://raw.githubusercontent.com/LibreOffice/core/082986e0cae7a351ff1aec9515dba3c453aec5c0/include/"
HEADERS = {
    "LibreOfficeKit/LibreOfficeKit.h": "b64561b8b1a19c7d06d91d52c821c68cf2fcbf0206d1cf0b742b4b0889c8cae4",
    "LibreOfficeKit/LibreOfficeKitTypes.h": "62534a5f692c327b0be1b6c0331ca160347e815f6f702cf3faf6a5cea44d6464",
}


def download(url: str, expected: str, target: Path) -> None:
    places = [url, *(url.replace(_PUBLISHER, mirror) for mirror in MIRRORS if url.startswith(_PUBLISHER)), url]
    for number, place in enumerate(places):
        try:
            with urllib.request.urlopen(place, timeout=60) as reply, target.open("wb") as handle:  # noqa: S310 - https
                shutil.copyfileobj(reply, handle, 1024 * 1024)
            break
        except OSError as error:  # The SHA-256 below decides what is accepted, wherever it came from.
            if number == len(places) - 1:
                raise
            print(f"refused by {place.split('/')[2]} ({error}); trying the next one", flush=True)
            time.sleep(5)
    with target.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != expected:
            raise SystemExit(f"the download is not the published file: {url}")


def data_archive(package: bytes) -> bytes:
    """The files of one DEB, which is an `ar` archive."""
    position = 8
    while position < len(package):
        name, size = package[position:position + 16].decode().strip(), int(package[position + 48:position + 58])
        position += 60
        if name.startswith("data.tar"):
            return package[position:position + size]
        position += size + size % 2
    raise SystemExit("a package without files")


def unpack(archive: Path, output: Path) -> None:
    """Keeps only what the packages put in LibreOffice's own folder: no menu entries, no system files."""
    with tarfile.open(archive) as outer:
        for entry in outer:
            if not entry.name.endswith(".deb"):
                continue
            stream = outer.extractfile(entry)
            if stream is None:
                raise SystemExit("unreadable package")
            with tarfile.open(fileobj=io.BytesIO(data_archive(stream.read()))) as inner:
                for member in inner:
                    parts = Path(member.name).parts
                    if parts[:1] == ("opt",) and len(parts) > 2:
                        member.name = "/".join(parts[2:])
                        inner.extract(member, output, filter="data")


def main() -> int:
    if len(sys.argv) not in (2, 3) or sys.argv[2:] not in ([], ["--engine-only"]):
        raise SystemExit(__doc__)
    output = Path(sys.argv[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    engine = output / linux_bundle.ENGINE
    with tempfile.TemporaryDirectory(dir=output) as raw:
        if not engine.is_dir() or linux_bundle.identity(engine) != linux_bundle.IDENTITY:
            archive, fresh = Path(raw) / "archive", Path(raw) / "engine"
            download(*ARCHIVE, archive)
            fresh.mkdir()
            unpack(archive, fresh)
            shutil.rmtree(engine, ignore_errors=True)
            fresh.rename(engine)
        found = linux_bundle.identity(engine)
        print("office engine", found, "pinned" if found == linux_bundle.IDENTITY else "NOT the pinned files")
        if len(sys.argv) == 2:
            for name, expected in HEADERS.items():
                header = Path(raw) / "include" / name
                header.parent.mkdir(parents=True, exist_ok=True)
                download(_CORE + name, expected, header)
            subprocess.run(  # noqa: S603 - fixed compiler and sources
                ["/usr/bin/g++", "-std=c++17", "-O2", "-fPIC", "-shared", "-fstack-protector-strong",
                 "-D_FORTIFY_SOURCE=2", "-Wl,-z,relro,-z,now", "-I", str(Path(raw) / "include"),
                 str(ROOT / "apps/desktop/native/macos_office.cpp"), "-o", str(output / linux_bundle.HELPER), "-ldl"],
                check=True)
            print("editor library built")
    return 0 if found == linux_bundle.IDENTITY else 1


if __name__ == "__main__":
    sys.exit(main())
