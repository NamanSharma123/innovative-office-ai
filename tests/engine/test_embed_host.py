"""TEST-EMB-01..08: the editor host (ADR 0009) against a fake window system. Real-editor tests are in
test_embed_real.py."""

from __future__ import annotations

import threading
import time

import pytest

from engine.embed import windows
from engine.embed.host import HostState, Region, RegionError
from engine.embed.windows import WindowsEditorHost

SHELL, EDITOR, PID = 100, 200, 4242


class FakeNative:
    def __init__(self) -> None:
        self.windows: dict[int, tuple[int, str, bool]] = {EDITOR: (PID, "SALFRAME", True)}
        self.answering, self.minimized, self.release = True, False, threading.Event()
        self.block_probe = False
        self.calls: list[tuple[str, tuple[int, ...]]] = []
        self.above = 0
        self.shows: list[bool] = []
        self.front = 0
        self.raised: list[tuple[int, int]] = []
        self.rect, self.shown, self.ignore_posts = (0, 0, 800, 600), True, False
        self.drawn = True

    def editor_windows(self, pid: int) -> list[int]:
        return [h for h, (owner, _, _) in self.windows.items() if owner == pid]

    def class_name(self, handle: int) -> str:
        return self.windows[handle][1]

    def owner_pid(self, handle: int) -> int:
        return self.windows[handle][0]

    def is_top_level(self, handle: int) -> bool:
        return self.windows[handle][2]

    def responds(self, handle: int, milliseconds: int) -> bool:
        if self.block_probe:
            self.release.wait(10)
        return self.answering

    def prepare(self, handle: int) -> None:
        self.calls.append(("prepare", (handle,)))

    def shell_minimized(self, shell: int) -> bool:
        return self.minimized

    def client_origin(self, shell: int) -> tuple[int, int]:
        return 10, 20

    def client_width(self, shell: int) -> int:
        return 2000

    def foreground(self) -> int:
        return self.front

    def raise_shell(self, shell: int, below: int) -> None:
        self.raised.append((shell, below))
        self.above = below

    def geometry(self, handle: int) -> tuple[int, int, int, int, bool]:
        return (*self.rect, self.shown)

    def window_above(self, shell: int) -> int:
        return self.above

    def place(self, handle: int, shell: int, x: int, y: int, width: int, height: int, show: bool) -> None:
        self.calls.append(("place", (handle, x, y, width, height)))
        self.shows.append(show)
        if not self.ignore_posts:
            self.rect = (x, y, width, height)
            self.shown = self.shown or show

    def painted(self, handle: int) -> bool:
        return self.drawn

    def hide(self, handle: int) -> None:
        self.calls.append(("hide", (handle,)))
        if not self.ignore_posts:
            self.shown = False

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]


def host_for(native: FakeNative, pid: list[int | None] | None = None, **options: float) -> WindowsEditorHost:
    current = pid if pid is not None else [PID]
    options.setdefault("attach_timeout", 5.0)
    options.setdefault("unresponsive_after", 0.15)
    return WindowsEditorHost(lambda: SHELL, lambda: current[0], native, **options)


def until(condition: object, seconds: float = 3.0) -> bool:
    assert callable(condition)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


REGION = Region(100, 50, 800, 600, 1000)


def test_region_refuses_what_a_page_could_send_wrongly() -> None:
    """TEST-EMB-01"""
    for bad in (
        (float("nan"), 0, 10, 10, 1000), (0, 0, -1, 10, 1000), (0, 0, 10, 10, 50), (0, 0, 10**9, 10, 1000),
        (0, 0, 10, 10, float("inf")), (True, 0, 10, 10, 1000),
    ):
        with pytest.raises(RegionError):
            Region(*bad)  # type: ignore[arg-type]
    with pytest.raises(RegionError):
        Region("1", 0, 10, 10, 1000)  # type: ignore[arg-type]
    assert Region(0, 0, 0, 0, 1000).empty


def test_adopts_only_the_editor_window_of_its_own_process() -> None:
    """TEST-EMB-02: another process, another class, a child window and the application window are never taken."""
    native = FakeNative()
    native.windows = {
        SHELL: (PID, "SALFRAME", True),  # the application itself, even if it claimed the editor's class
        301: (9999, "SALFRAME", True),  # a LibreOffice window of someone else's process
        302: (PID, "SALSUBFRAME", True),  # a dialog or helper window of the editor
        303: (PID, "SALFRAME", False),  # a child window
    }
    host = host_for(native, attach_timeout=0.3)
    host.start()
    assert until(lambda: host.status().state is HostState.FAILED)
    assert host.status().reason == "editor_window_not_found"
    assert host.adopted is None
    assert native.calls == []
    host.stop()


def test_hides_before_preparing_then_places_scaled_to_the_display() -> None:
    """TEST-EMB-03: no stand-alone window, however brief; physical size = css size x (client width / viewport)."""
    native = FakeNative()
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: host.status().state is HostState.READY)
    assert native.names()[:2] == ["hide", "prepare"]
    place = next(args for name, args in native.calls if name == "place")
    assert place == (EDITOR, 10 + 200, 20 + 100, 1600, 1200)  # scale 2.0 (2000 px client / 1000 css px)
    host.stop()


def test_unresponsive_editor_is_reported_and_nothing_is_posted_to_it() -> None:
    """TEST-EMB-04"""
    native = FakeNative()
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: host.status().state is HostState.READY)
    native.answering = False
    assert until(lambda: host.status().state is HostState.UNRESPONSIVE)
    assert host.status().reason == "editor_not_answering"
    posted = len(native.calls)
    host.set_region(Region(0, 0, 500, 400, 1000))
    time.sleep(0.4)
    assert len(native.calls) == posted  # no move queued to a window that does not answer
    native.answering = True
    assert until(lambda: host.status().state is HostState.READY)
    assert until(lambda: any(name == "place" and args[3] == 1000 for name, args in native.calls))
    host.stop()


def test_status_and_stop_never_wait_for_a_stuck_editor(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST-EMB-05: the caller (the application's request thread) is not held by the editor."""
    monkeypatch.setattr(windows, "WORKER_STALL_SECONDS", 0.3)
    native = FakeNative()
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: host.status().state is HostState.READY)
    native.block_probe = True  # the next native call hangs, like a call into a frozen editor
    began = time.monotonic()
    assert until(lambda: host.status().state is HostState.UNRESPONSIVE, 2.0)
    assert time.monotonic() - began < 2.0
    started = time.monotonic()
    host.status()
    host.set_region(REGION)
    host.set_overlay_open(True)
    host.stop()
    assert time.monotonic() - started < 2.0
    assert host.status().state is HostState.CLOSED
    native.release.set()


def test_overlay_and_minimize_hide_the_editor_without_closing_it() -> None:
    """TEST-EMB-06"""
    native = FakeNative()
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: host.status().state is HostState.READY)
    host.set_overlay_open(True)
    assert until(lambda: native.names().count("hide") >= 2)
    count = native.names().count("hide")
    time.sleep(0.2)
    assert native.names().count("hide") == count  # hidden once, not on every tick
    host.set_overlay_open(False)
    before = native.names().count("place")
    assert until(lambda: native.names().count("place") > before)
    native.minimized = True
    assert until(lambda: native.names().count("hide") > count)
    assert host.status().state is HostState.READY
    host.stop()


def test_following_another_window_coming_in_front() -> None:
    """TEST-EMB-07"""
    native = FakeNative()
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: host.status().state is HostState.READY)
    placed = native.names().count("place")
    time.sleep(0.2)
    assert native.names().count("place") == placed  # unchanged rectangle and neighbour: nothing is posted again
    native.above = 777
    assert until(lambda: native.names().count("place") > placed)
    host.stop()


def test_editor_end_closes_the_host() -> None:
    """TEST-EMB-08"""
    current: list[int | None] = [PID]
    host = host_for(FakeNative(), current)
    host.start()
    assert until(lambda: host.status().state is HostState.READY or host.adopted is not None)
    current[0] = None
    assert until(lambda: host.status().state is HostState.CLOSED)
    assert host.status().reason == "editor_ended"
    host.stop()


def test_ready_means_the_window_really_is_in_place_and_it_is_corrected_when_the_editor_moves_itself() -> None:
    """TEST-EMB-09: a busy editor has not applied the post yet; a late start-up step moves the window away."""
    native = FakeNative()
    native.ignore_posts = True  # the editor is busy loading: posts are not applied yet
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: native.names().count("place") >= 2)  # it posts again, but not on every tick
    assert host.status().state is HostState.WAITING
    assert native.names().count("place") <= 12
    native.ignore_posts = False
    assert until(lambda: host.status().state is HostState.READY)
    posts = native.names().count("place")
    native.rect = (0, 0, 1550, 830)  # the editor finishes its start-up and sets its own size
    assert until(lambda: native.names().count("place") > posts)
    assert native.rect[2:] == (1600, 1200)
    host.stop()


def test_a_hidden_editor_window_is_prepared_and_placed_without_ever_being_shown_by_the_host() -> None:
    """TEST-EMB-11: LibreOffice started with --invisible and a hidden document: no stand-alone window is possible."""
    native = FakeNative()
    native.shown = False  # the document was loaded hidden
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: host.status().placed)
    assert "hide" not in native.names()  # nothing visible to hide
    assert native.names()[0] == "prepare"
    assert host.status().state is HostState.WAITING  # not READY until the editor shows itself
    assert not any(native.shows)
    native.shown = True  # the broker's setVisible(True)
    assert until(lambda: host.status().state is HostState.READY)
    host.set_overlay_open(True)
    assert until(lambda: not native.shown)
    host.set_overlay_open(False)
    assert until(lambda: native.shown)  # shown again by the host: it had been visible before
    assert native.shows[-1] is True
    host.stop()


def test_the_application_window_comes_forward_with_the_editor() -> None:
    """TEST-EMB-12: the person clicked into the editor; the editor must not float alone above other programs."""
    native = FakeNative()
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: host.status().state is HostState.READY)
    assert native.raised == []  # nothing is raised while the application window itself has the focus
    native.front = EDITOR
    native.above = 555  # another program is above the application window
    assert until(lambda: native.raised == [(SHELL, EDITOR)])
    time.sleep(0.4)
    assert native.raised == [(SHELL, EDITOR)]  # once, not on every tick
    native.front = 999  # the focus went to another program
    native.above = 555
    time.sleep(0.4)
    assert native.raised == [(SHELL, EDITOR)]
    host.stop()


def test_a_frame_shown_in_place_that_draws_nothing_is_reported_as_not_painted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST-EMB-70: the blank editing area seen on the installed build: frame visible, every child window hidden."""
    monkeypatch.setattr("engine.embed.windows.PAINT_GRACE_SECONDS", 0.2)
    native = FakeNative()
    native.drawn = False
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: host.status().state is HostState.READY)
    assert until(lambda: not host.status().painted)
    native.drawn = True  # the editor draws after all (for example after it was asked to show itself again)
    assert until(lambda: host.status().painted)
    host.stop()


def test_a_hidden_editor_is_not_judged_by_what_it_draws(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("engine.embed.windows.PAINT_GRACE_SECONDS", 0.1)
    native = FakeNative()
    host = host_for(native)
    host.set_region(REGION)
    host.start()
    assert until(lambda: host.status().state is HostState.READY)
    host.set_overlay_open(True)
    native.drawn = False
    time.sleep(0.4)
    assert host.status().painted
    host.stop()
