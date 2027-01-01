"""TEST-PERF-GTK: without a graphics card the Ubuntu window draws without layers, with one nothing is changed."""

from pathlib import Path

import pytest

from ioai_launcher import linux_window


def test_a_card_counts_only_if_this_account_may_use_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIBGL_ALWAYS_SOFTWARE", raising=False)
    assert not linux_window.has_graphics_card(tmp_path / "missing")
    (tmp_path / "card0").touch()  # a screen alone cannot draw
    assert not linux_window.has_graphics_card(tmp_path)
    device = tmp_path / "renderD128"
    device.touch()
    assert linux_window.has_graphics_card(tmp_path)
    monkeypatch.setattr(linux_window.os, "access", lambda *_: False)
    assert not linux_window.has_graphics_card(tmp_path)
    monkeypatch.undo()
    monkeypatch.setenv("LIBGL_ALWAYS_SOFTWARE", "1")
    assert not linux_window.has_graphics_card(tmp_path)


@pytest.mark.parametrize(("card", "before", "after"), [
    (True, None, None), (False, None, "1"), (False, "0", "0")])
def test_webkit_is_told_only_without_a_card_and_a_choice_already_made_stays(
        card: bool, before: str | None, after: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    name = "WEBKIT_DISABLE_COMPOSITING_MODE"
    monkeypatch.setenv(name, "restored after the test")
    monkeypatch.delenv(name)
    if before:
        monkeypatch.setenv(name, before)
    monkeypatch.setattr(linux_window, "has_graphics_card", lambda: card)
    linux_window.draw_without_layers()
    assert linux_window.os.environ.get(name) == after
