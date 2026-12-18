"""The offline Setup.ps1 (scripts/packaging/media): its trust boundary is the media manifest. Real PowerShell, synthetic
media. A damaged, resized, unlisted or missing file must stop it before anything is installed; Plan changes nothing.
Skips are NOT RUN, never passes."""

import hashlib
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SETUP = ROOT / "scripts/packaging/media/Setup.ps1"
POWERSHELL = shutil.which("powershell")
pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="NOT RUN: needs Windows PowerShell")
COMPONENTS = ("app", "engine", "translation", "assistant-lite", "assistant-standard")


def make_media(folder: Path) -> Path:
    folder.mkdir()
    files = []
    for component in COMPONENTS:
        archive = folder / f"{component}.zip"
        with zipfile.ZipFile(archive, "w") as target:
            target.writestr("README.txt", component)
        files.append({
            "component": component, "file": archive.name, "bytes": archive.stat().st_size,
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest().upper(),
        })
    (folder / "MEDIA-MANIFEST.json").write_text(json.dumps({"format": 1, "files": files}), encoding="utf-8")
    shutil.copyfile(SETUP, folder / "Setup.ps1")
    return folder


def run(media: Path, target: Path, action: str, edition: str = "Core") -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed arguments, synthetic folders
        [
            str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(media / "Setup.ps1"),
            "-Action", action, "-Edition", edition, "-Target", str(target),
            "-EngineRoot", str(target.parent / "engine"), "-Media", str(media),
        ],
        capture_output=True, text=True, timeout=180, check=False,
    )


def test_plan_changes_nothing(tmp_path: Path) -> None:
    media, target = make_media(tmp_path / "media"), tmp_path / "app"
    result = run(media, target, "Plan")
    assert result.returncode == 2, result.stdout + result.stderr
    assert "nothing was changed" in result.stdout.lower()
    assert not target.exists() and not (tmp_path / "engine").exists() and not Path(f"{target}.staging").exists()
    assert sorted(path.name for path in media.iterdir()) == sorted(
        [*(f"{c}.zip" for c in COMPONENTS), "MEDIA-MANIFEST.json", "Setup.ps1"])


def test_a_damaged_component_stops_the_install_before_anything_is_written(tmp_path: Path) -> None:
    media, target = make_media(tmp_path / "media"), tmp_path / "app"
    damaged = media / "engine.zip"
    with zipfile.ZipFile(damaged, "w") as archive:  # same name, different content and (here) different size
        archive.writestr("README.txt", "engine, but not the published file")
    result = run(media, target, "Install")
    assert result.returncode == 1
    assert "damaged" in result.stdout or "wrong size" in result.stdout
    assert not target.exists() and not (tmp_path / "engine").exists() and not Path(f"{target}.staging").exists()


def test_same_size_but_different_content_is_refused(tmp_path: Path) -> None:
    media, target = make_media(tmp_path / "media"), tmp_path / "app"
    path = media / "app.zip"
    data = bytearray(path.read_bytes())
    data[-30] ^= 0xFF  # flip one byte inside the archive, size unchanged
    path.write_bytes(bytes(data))
    result = run(media, target, "Install")
    assert result.returncode == 1 and "SHA-256 differs" in result.stdout
    assert not target.exists()


def test_a_missing_component_or_manifest_is_refused(tmp_path: Path) -> None:
    media, target = make_media(tmp_path / "media"), tmp_path / "app"
    (media / "translation.zip").unlink()
    result = run(media, target, "Install")
    assert result.returncode == 1 and "Missing file for 'translation'" in result.stdout
    (media / "MEDIA-MANIFEST.json").unlink()
    result = run(media, target, "Install")
    assert result.returncode == 1 and "not complete installation media" in result.stdout
    assert not target.exists()


def test_an_edition_checks_only_its_own_files(tmp_path: Path) -> None:
    media, target = make_media(tmp_path / "media"), tmp_path / "app"
    (media / "assistant-standard.zip").unlink()
    result = run(media, target, "Plan", "Core")
    assert result.returncode == 2
    result = run(media, target, "Plan", "Full")
    assert result.returncode == 2  # Plan does not read the files; Install would refuse (next test)
    result = run(media, target, "Install", "Full")
    assert result.returncode == 1 and "assistant-standard" in result.stdout
