"""TEST-PERF-GTK: without a graphics card the Ubuntu window draws without layers, with one nothing is changed."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core import runtime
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


@pytest.mark.parametrize("card", [True, False])
def test_the_window_is_told_before_the_application_loads(card: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    view = Mock()

    class Base:
        def __init__(self, _window: object) -> None:
            self.webview, self.manager, self.cookie_manager = view, Mock(), Mock()

    kit = SimpleNamespace(HardwareAccelerationPolicy=SimpleNamespace(NEVER="never"))
    gtk = SimpleNamespace(BrowserView=Base, webkit=kit, glib=Mock())
    monkeypatch.setattr(linux_window, "has_graphics_card", lambda: card)
    monkeypatch.setattr(linux_window, "cookie_for_session", lambda *_: "cookie")
    session = runtime.Session(48123, runtime.new_token())
    linux_window._guarded_view(gtk, Mock(), session, {"loaded": False, "ready": False, "failed": False})(Mock())
    told = view.get_settings().set_hardware_acceleration_policy
    assert told.call_args_list == ([] if card else [(("never",),)])
    gtk.glib.idle_add.assert_not_called()  # the guard did not give up
    view.load_uri.assert_not_called()
