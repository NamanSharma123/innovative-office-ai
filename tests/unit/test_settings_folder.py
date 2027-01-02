"""On Linux the settings lie in XDG_CONFIG_HOME. An earlier version's settings count until the next change."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from core import app_settings
from core.app_settings import AppSettings
from ioai_launcher.app_dirs import settings_directory


@pytest.fixture(autouse=True)
def _as_before() -> Iterator[None]:
    yield
    app_settings.keep_in(None)


def test_the_folder_follows_the_system(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: Path("/home/person"))
    assert settings_directory("linux", {"XDG_CONFIG_HOME": "/elsewhere"}) == Path("/elsewhere/innovative-office-ai")
    for ignored in ({}, {"XDG_CONFIG_HOME": "relative"}):
        assert settings_directory("linux", ignored) == Path("/home/person/.config/innovative-office-ai")
    assert settings_directory("win32", {}) is None
    assert settings_directory("darwin", {}) is None


def test_settings_move_with_the_next_change(tmp_path: Path) -> None:
    data, own, application = tmp_path / "data", tmp_path / "config" / "innovative-office-ai", tmp_path / "app"
    data.mkdir()
    app_settings.save(data, AppSettings(theme="dark"))
    app_settings.keep_in(own)
    assert app_settings.load(data, application).theme == "dark"
    app_settings.save(data, AppSettings(theme="system"))
    assert app_settings.load(data, application).theme == "system"
    assert (own / "settings.json").is_file()
    assert '"dark"' in (data / "settings.json").read_text(encoding="utf-8")
