"""Shared fixtures: a configured launch session that is always torn down."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from core import runtime

PORT = 50123


@pytest.fixture
def session() -> Iterator[runtime.Session]:
    active = runtime.Session(port=PORT, token=runtime.new_token())
    runtime.configure(active)
    yield active
    runtime.configure(None)


@pytest.fixture
def fake_ui(tmp_path: Path) -> Path:
    """A minimal stand-in for the compiled UI, with a file beside it that must never be served."""
    root = tmp_path / "ui"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_bytes(b'<!doctype html><script type="module" src="/assets/app.js"></script>\n')
    (root / "assets" / "app.js").write_bytes(b"export {};\n")
    (root / "secret.txt").write_bytes(b"TOP-SECRET")
    return root
