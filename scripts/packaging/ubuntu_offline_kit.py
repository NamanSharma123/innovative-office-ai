"""Puts the DEB and every Ubuntu package it needs in one folder, which installs on Ubuntu 24.04 without internet.

    python scripts/packaging/ubuntu_offline_kit.py build/preview/<name>.deb <new kit folder>

Needs the internet, Docker and dpkg-scanpackages on the build computer only. The packages come from Ubuntu's signed
archive, downloaded by apt in a plain Ubuntu 24.04 container. An unsigned development kit: the checksums show damage,
not who made it. Do not publish it; Ubuntu's packages have their own licence conditions.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from build_alpha import sha256

IMAGE = "ubuntu:24.04"
DOCKER = "/usr/bin/docker"
INSTALL = """#!/bin/sh
# Installs or upgrades Innovative Office AI from this folder. No internet is used.
set -eu
if [ "$(id -u)" != 0 ]; then echo "Run: sudo sh Install.sh" >&2; exit 1; fi
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
cd "$here"
sha256sum --check --quiet SHA256SUMS.txt
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
chmod 755 "$work"
# apt looks at this folder only, and keeps its usual lists and sources as they are.
echo "deb [trusted=yes] file:$(printf %s "$here" | sed 's/ /%20/g')/packages ./" > "$work/kit.list"
mkdir "$work/lists"
set -- -o Dir::Etc::sourcelist="$work/kit.list" -o Dir::Etc::sourceparts=- -o Dir::State::lists="$work/lists" \\
  -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=
apt-get "$@" -qq update
DEBIAN_FRONTEND=noninteractive apt-get "$@" install -y --no-install-recommends innovative-office-ai-preview
echo "Installed. Open Innovative Office AI from the applications menu."
"""
README = """Innovative Office AI: offline development kit for Ubuntu 24.04 (x64)

Install or upgrade:  sudo sh Install.sh
Remove:              sudo apt-get remove innovative-office-ai-preview
Your documents and settings stay in your home folder in both cases.

Internal unsigned preview. Synthetic data only.
"""


def download(container_folder: Path, *wanted: str) -> None:
    """Everything `wanted` needs on a bare Ubuntu, as files. Nothing is installed."""
    (container_folder / "partial").mkdir(parents=True)
    owner = f"{os.getuid()}:{os.getgid()}"
    script = ("apt-get -qq update && apt-get install -y -qq --download-only --no-install-recommends"
              ' -o Dir::Cache::archives=/out -o APT::Sandbox::User=root "$@"; code=$?;'
              f" rm -rf /out/partial /out/lock; chown -R {owner} /out; exit $code")
    subprocess.run(  # noqa: S603 - fixed tool and package names
        [DOCKER, "run", "--rm", "-v", f"{container_folder}:/out", IMAGE, "sh", "-c", script, "sh", *wanted],
        check=True, stdout=subprocess.DEVNULL,
    )


def main() -> int:
    from desktop_preview import DEPENDS

    if len(sys.argv) != 3 or sys.platform != "linux":
        raise SystemExit(__doc__)
    package, kit = Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve()
    packages = kit / "packages"
    download(packages, *DEPENDS)
    shutil.copy2(package, packages)
    index = subprocess.run(["/usr/bin/dpkg-scanpackages", "--multiversion", "."], cwd=packages, check=True,  # noqa: S603
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    (packages / "Packages").write_bytes(index)
    (kit / "Install.sh").write_text(INSTALL, encoding="ascii")
    (kit / "README.txt").write_text(README, encoding="ascii")
    (kit / "SHA256SUMS.txt").write_text("".join(
        f"{sha256(file)}  {file.relative_to(kit).as_posix()}\n" for file in sorted(kit.rglob("*")) if file.is_file()
    ), encoding="ascii")
    size = sum(file.stat().st_size for file in packages.iterdir())
    print(f"kit: {len(list(packages.glob('*.deb')))} packages, {size // 1024 // 1024} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
