"""The C++ runtime that the packaged translator needs on Windows is copied, or the build stops."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PACKAGING = Path(__file__).resolve().parents[2] / "scripts/packaging"


@pytest.fixture
def build(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    spec = importlib.util.spec_from_file_location("build_alpha_under_test", PACKAGING / "build_alpha.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec.loader.exec_module(module)
    (tmp_path / "site/sentencepiece").mkdir(parents=True)
    found = SimpleNamespace(submodule_search_locations=[str(tmp_path / "site/sentencepiece")])
    monkeypatch.setattr(module, "find_spec", lambda name: found)
    return module


def test_the_runtime_folder_is_copied_whole(build, tmp_path: Path) -> None:
    libraries = tmp_path / "site/sentencepiece.libs"
    libraries.mkdir()
    (libraries / "msvcp140-abc.dll").write_bytes(b"x")
    (libraries / ".load-order").write_bytes(b"y")
    build.add_runtime(tmp_path / "inside")
    assert {item.name for item in (tmp_path / "inside/sentencepiece.libs").iterdir()} == {
        "msvcp140-abc.dll", ".load-order"}


def test_a_missing_runtime_stops_the_build(build, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        build.add_runtime(tmp_path / "inside")


def test_both_windows_packages_copy_it() -> None:
    for name in ("build_alpha.py", "desktop_preview.py"):
        assert "    add_runtime(" in (PACKAGING / name).read_text(encoding="utf-8")
