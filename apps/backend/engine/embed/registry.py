"""Where the application window registers itself for the editor host, like the file pickers do (ADR 0009).

The page never sees a window handle: the shell hands its own handle to this module, in the same process, and the
host reads it from here. Nothing in this module is reachable from the network.
"""

from __future__ import annotations

from collections.abc import Callable

_provider: Callable[[], int | None] | None = None


def set_shell_window(provider: Callable[[], int | None] | None) -> None:
    global _provider
    _provider = provider


def shell_handle() -> int | None:
    provider = _provider
    if provider is None:
        return None
    try:
        handle = provider()
    except Exception:  # a window that is closing or not created yet
        return None
    return handle if isinstance(handle, int) and handle > 0 else None
