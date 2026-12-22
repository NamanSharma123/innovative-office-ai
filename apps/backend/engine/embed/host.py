"""The platform-neutral editor host (ADR 0009).

The editing surface is the real restricted LibreOffice window. React owns the page around it and tells the host, over
the authenticated API, where the editing area is. The host never takes a window handle, a process id or a command from
the page. Each platform supplies one implementation of `EditorHost`; only Windows exists in Phase 1.

Rules every implementation keeps:
- No call into the editor process happens on the thread that runs the application window. A hung editor must not
  hang the application (measured 2026-12-15: an owner or child relation to the editor window made the resize of the
  application window wait for the frozen editor; an independent, asynchronously placed window did not).
- Only a window of the process this application started, with the editor's window class, is ever adopted.
- Every wait is bounded and the status is always readable without waiting for the editor.
"""

from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from dataclasses import dataclass

MAX_COORDINATE = 20_000
MIN_VIEWPORT, MAX_VIEWPORT = 100, 20_000


class HostState(enum.Enum):
    WAITING = "waiting"  # the editor was started; its window has not been seen yet
    READY = "ready"  # the editor window is placed over the editing area
    UNRESPONSIVE = "unresponsive"  # the editor stopped answering; the application is unaffected
    FAILED = "failed"  # no usable editor window appeared in time
    CLOSED = "closed"  # the editor ended or the host was stopped


@dataclass(frozen=True)
class HostStatus:
    state: HostState
    reason: str = ""
    unresponsive_seconds: float = 0.0
    placed: bool = False  # the editor window is adopted and lies exactly over the editing area (shown or not)
    # False when the editor frame is shown in place but none of its own child windows is visible for a few seconds
    # (the editing area would be blank although the editor answers).
    painted: bool = True


class RegionError(ValueError):
    """The page sent a rectangle that is not a plausible editing area."""


@dataclass(frozen=True)
class Region:
    """The editing area, in CSS pixels of the page, with the width of the page's viewport in the same unit.

    The viewport width is how the host learns the display scale without trusting a claimed pixel ratio: the physical
    width of the window's client area divided by it.
    """

    x: float
    y: float
    width: float
    height: float
    viewport_width: float

    def __post_init__(self) -> None:
        values = (self.x, self.y, self.width, self.height, self.viewport_width)
        if not all(isinstance(value, int | float) and not isinstance(value, bool) for value in values):
            raise RegionError("numbers only")
        if not all(value == value and abs(value) <= MAX_COORDINATE for value in values):  # NaN fails the first test
            raise RegionError("out of range")
        if self.x < 0 or self.y < 0 or self.width < 0 or self.height < 0:
            raise RegionError("negative size")
        if not MIN_VIEWPORT <= self.viewport_width <= MAX_VIEWPORT:
            raise RegionError("viewport out of range")

    @property
    def empty(self) -> bool:
        return self.width < 1 or self.height < 1


class EditorHost(ABC):
    @abstractmethod
    def start(self) -> None:
        """Begins following the editor. Never blocks on it."""

    def expect_window(self, handle: int) -> None:
        """The document's window, as the editor reports it. A hint: the host still verifies whose window it is."""
        return None

    @abstractmethod
    def set_region(self, region: Region) -> None:
        """Where the editing area is now. Returns at once; the placement happens on the host's own thread."""

    @abstractmethod
    def set_overlay_open(self, overlay_open: bool) -> None:
        """A page menu, palette or dialog needs the area the editor covers: hide the editor, keeping its state."""

    @abstractmethod
    def status(self) -> HostStatus:
        """The current state, readable at any time without waiting for the editor."""

    @abstractmethod
    def stop(self) -> None:
        """Stops following the editor. It does not close the editor or the document."""
