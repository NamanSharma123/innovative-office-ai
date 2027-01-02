"""Which files of the Windows office engine are only for languages that the editor does not use."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "dev"))

import fetch_office_engine_windows as windows  # noqa: E402

from engine import linux_bundle  # noqa: E402

NEEDED = (
    "program/mergedlo.dll", "program/resource/common/fonts/opens___.ttf", "share/extensions/dict-hi/hi_IN.dic",
    "share/extensions/dict-en/en_US.aff", "share/extensions/nlpsolver/description.xml", "share/registry/main.xcd",
    "share/registry/ctl_hi.xcd", "share/registry/Langpack-en-US.xcd", "share/registry/res/fcfg_langpack_en-US.xcd",
    "license.txt", "NOTICE",
)
OTHERS = (
    "program/resource/de/LC_MESSAGES/sw.mo", "share/extensions/dict-de/de_DE_frami.dic",
    "share/registry/Langpack-de.xcd", "share/registry/res/registry_de.xcd", "share/registry/res/fcfg_langpack_de.xcd",
)


@pytest.mark.parametrize("name", NEEDED)
def test_what_the_editor_needs_stays(name: str) -> None:
    assert not windows.other_language(name)


@pytest.mark.parametrize("name", OTHERS)
def test_other_languages_go(name: str) -> None:
    assert windows.other_language(name)


def test_the_smaller_copy_leaves_the_original_alone(tmp_path: Path) -> None:
    engine, copy = tmp_path / "engine", tmp_path / "new" / "engine"
    for name in NEEDED + OTHERS:
        (engine / name).parent.mkdir(parents=True, exist_ok=True)
        (engine / name).write_text(name)
    windows.copy_smaller(engine, copy)
    assert {path.relative_to(copy).as_posix() for path in copy.rglob("*") if path.is_file()} == set(NEEDED)
    assert not (copy / "program/resource/de").exists()
    assert all((engine / name).read_text() == name for name in NEEDED + OTHERS)


def test_only_the_published_files_are_made_smaller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine, left = tmp_path / "engine", tmp_path / "engine-smaller"
    left.mkdir()
    (left / "half").write_text("a step that was stopped")
    for name in NEEDED + OTHERS:
        (engine / name).parent.mkdir(parents=True, exist_ok=True)
        (engine / name).write_text(name)
    before = linux_bundle.identity(engine)
    windows.make_smaller(engine)
    assert linux_bundle.identity(engine) == before  # not the published checksum: left as it is, and refused later
    monkeypatch.setattr(windows, "COMPLETE", before)
    windows.make_smaller(engine)
    assert {path.relative_to(engine).as_posix() for path in engine.rglob("*") if path.is_file()} == set(NEEDED)
    assert [path.name for path in tmp_path.iterdir()] == ["engine"]
