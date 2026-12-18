"""The configured data folder is untrusted input, and development cleanup stays inside its root (TEST-STO)."""

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core import private_dirs
from ioai_launcher.app_dirs import data_directory

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "dev" / "dev_storage.py"
_SPEC = importlib.util.spec_from_file_location("dev_storage", _SCRIPT)
assert _SPEC and _SPEC.loader
dev_storage = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(dev_storage)


def test_a_configured_folder_is_created_private_and_used(tmp_path: Path) -> None:
    """TEST-STO-01"""
    target = tmp_path / "डेटा folder"
    assert data_directory(environment={"IOAI_DATA_DIR": str(target)}) == target
    assert target.is_dir()
    (target / "db").mkdir()
    assert data_directory(environment={"IOAI_DATA_DIR": str(target)}) == target


@pytest.mark.parametrize("value", ["relative\\data", r"\\192.0.2.1\share\data", "//192.0.2.1/share/data"])
def test_relative_and_network_locations_are_refused(value: str) -> None:
    """TEST-STO-02"""
    with pytest.raises(RuntimeError, match="absolute local path"):
        data_directory(environment={"IOAI_DATA_DIR": value})


def test_synchronised_and_traversing_locations_are_refused(tmp_path: Path) -> None:
    """TEST-STO-03"""
    environment = {"IOAI_DATA_DIR": str(tmp_path / "OneDrive" / "data"), "OneDrive": str(tmp_path / "onedrive")}
    if sys.platform == "win32":
        with pytest.raises(RuntimeError, match="synchronised"):
            data_directory(environment=environment)
    with pytest.raises(RuntimeError, match="absolute local path"):
        data_directory(environment={"IOAI_DATA_DIR": str(tmp_path / "a" / ".." / "b")})
    assert not (tmp_path / "OneDrive" / "data").exists() or sys.platform != "win32"


@pytest.mark.skipif(sys.platform != "darwin", reason="NOT RUN: macOS cloud storage paths")
def test_macos_icloud_and_cloud_storage_overrides_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-STO-03: don't persist application state in user-synchronised folders."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for root in (
        tmp_path / "Library" / "Mobile Documents" / "com~apple~CloudDocs",
        tmp_path / "Library" / "CloudStorage",
    ):
        with pytest.raises(RuntimeError, match="synchronised"):
            data_directory(environment={"IOAI_DATA_DIR": str(root / "ioai-data")})


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: uses a Windows junction")
def test_a_folder_reached_through_a_junction_is_refused(tmp_path: Path) -> None:
    """TEST-STO-04"""
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    subprocess.run(  # noqa: S603 - fixed arguments on temporary paths
        [os.environ["COMSPEC"], "/c", "mklink", "/J", str(link), str(real)], check=True, capture_output=True,
    )
    with pytest.raises(RuntimeError, match="through a link"):
        data_directory(environment={"IOAI_DATA_DIR": str(link / "data")})
    assert not (real / "data").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows access lists")
def test_an_existing_folder_others_can_read_is_refused_and_not_changed(tmp_path: Path) -> None:
    """TEST-STO-05"""
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "someone.txt").write_text("x", encoding="utf-8")
    icacls = str(Path(os.environ["SYSTEMROOT"]) / "System32" / "icacls.exe")
    subprocess.run([icacls, str(shared), "/grant", "*S-1-5-32-545:(OI)(CI)R"], check=True,  # noqa: S603
                   capture_output=True)
    before = subprocess.run([icacls, str(shared)], check=True, capture_output=True).stdout  # noqa: S603
    with pytest.raises(RuntimeError, match="not private"):
        data_directory(environment={"IOAI_DATA_DIR": str(shared)})
    assert subprocess.run([icacls, str(shared)], check=True, capture_output=True).stdout == before  # noqa: S603


def test_missing_parents_and_unusable_values_are_refused_without_creating_anything(tmp_path: Path) -> None:
    """TEST-STO-08"""
    for value in (str(tmp_path / "absent" / "data"), str(tmp_path / "bad\0name")):
        with pytest.raises(RuntimeError):
            data_directory(environment={"IOAI_DATA_DIR": value})
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows access lists")
def test_a_marker_file_alone_does_not_make_a_development_root(tmp_path: Path) -> None:
    """TEST-STO-09"""
    (tmp_path / dev_storage.MARKER).write_text("planted", encoding="utf-8")
    with pytest.raises(OSError):
        dev_storage.main(["check", str(tmp_path)])


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows access lists")
@pytest.mark.parametrize(("grant", "refused"), [("M", True), ("(DC)", True), ("(WDAC)", True), ("R", False),
                                                ("(AD)", False)])
def test_a_parent_that_lets_others_swap_the_folder_is_refused(tmp_path: Path, grant: str, refused: bool) -> None:
    """TEST-STO-10"""
    outer = tmp_path / "outer"
    (outer / "inner").mkdir(parents=True)
    icacls = str(Path(os.environ["SYSTEMROOT"]) / "System32" / "icacls.exe")
    subprocess.run([icacls, str(outer), "/grant", f"*S-1-5-11:{grant}"], check=True,  # noqa: S603
                   capture_output=True)
    # The right is on a grandparent: every ancestor counts, not only the parent.
    target = outer / "inner" / "data"
    environment = {"IOAI_DATA_DIR": str(target)}
    if refused:
        with pytest.raises(RuntimeError, match="not private"):
            data_directory(environment=environment)
        assert not target.exists()
    else:
        assert data_directory(environment=environment) == target


@pytest.mark.skipif(sys.platform != "win32", reason="NOT RUN: Windows access lists")
def test_unknown_access_right_codes_fail_closed() -> None:
    """TEST-STO-11"""
    assert private_dirs._access_mask("0x1301bf") == 0x1301BF
    assert private_dirs._access_mask("SDGR") == 0x80010000
    with pytest.raises(private_dirs.PrivateDirectoryError):
        private_dirs._access_mask("ZZ")


def test_cleanup_previews_by_default_and_removes_only_old_leftovers(tmp_path: Path) -> None:
    """TEST-STO-06"""
    root = tmp_path / "dev"
    dev_storage.init(root)
    temp = root / "temp"
    old = time.time() - 10 * 86400
    for name in ("ioai-old", "ioai-busy", "keep-me", "pytest-of-x"):
        (temp / name).mkdir()
        (temp / name / "f").write_bytes(b"data")
    for name in ("ioai-old", "keep-me", "pytest-of-x"):
        os.utime(temp / name / "f", (old, old))
        os.utime(temp / name, (old, old))
    os.utime(temp / "ioai-busy", (old, old))  # the folder looks old, a file inside is new
    (root / "runtime" / "db").mkdir()
    assert [p.name for p in dev_storage.stale_entries(root, 3)] == ["ioai-old", "pytest-of-x"]
    dev_storage.clean(root, 3, apply=False)
    assert (temp / "ioai-old").exists()
    assert dev_storage.clean(root, 3, apply=True) == 8
    assert sorted(p.name for p in temp.iterdir()) == ["ioai-busy", "keep-me"]
    assert (root / "runtime" / "db").is_dir()


def test_preflight_refuses_a_run_without_enough_free_space(tmp_path: Path) -> None:
    """TEST-STO-12"""
    assert dev_storage.main(["preflight", str(tmp_path), "--min-free-gb", "0"]) == 0
    assert dev_storage.main(["preflight", str(tmp_path), "--min-free-gb", "1000000"]) == 1


def test_cleanup_refuses_a_folder_it_did_not_create(tmp_path: Path) -> None:
    """TEST-STO-07"""
    (tmp_path / "temp" / "ioai-x").mkdir(parents=True)
    with pytest.raises(SystemExit):
        dev_storage.clean(tmp_path, 3, apply=True)
    with pytest.raises(SystemExit):
        dev_storage.init(tmp_path)
    with pytest.raises(SystemExit):
        dev_storage.main(["clean", str(tmp_path), "--older-than-days", "0", "--apply"])
    assert (tmp_path / "temp" / "ioai-x").is_dir()
