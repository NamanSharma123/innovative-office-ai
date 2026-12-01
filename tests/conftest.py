"""Shared fixtures: a configured launch session that is always torn down."""

from collections.abc import Iterator
from pathlib import Path

import personal_guard
import pytest

from core import runtime

# No test process may touch the user's Documents, Downloads, Desktop or other personal folders.
personal_guard.install()

PORT = 50123


@pytest.fixture(autouse=True)
def _real_database_files(django_db_blocker: pytest.FixtureRequest) -> Iterator[None]:
    """Tests use real SQLite files under tmp_path. The default database name is empty, so nothing else can."""
    with django_db_blocker.unblock():  # type: ignore[attr-defined]
        yield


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
