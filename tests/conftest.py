"""Shared fixtures: a configured launch session that is always torn down."""

import os
from collections.abc import Iterator
from pathlib import Path

import personal_guard
import pytest

from core import runtime
from jobs import process_runner

# No test process may touch the user's Documents, Downloads, Desktop or other personal folders.
personal_guard.install()

# The product entry point sets this before it creates any storage; tests that drive LocalServer directly need the
# same, or SQLite creates a database readable by others and the next start correctly refuses it.
if os.name == "posix":
    os.umask(0o077)

# Workers start with a minimal environment, so coverage's own variable would not reach them. Only the test run
# forwards it, and only that one variable; the product's worker environment is unchanged (TEST-JOB checks it).
_COVERAGE = "COVERAGE_PROCESS_CONFIG"
if _COVERAGE in os.environ:
    _product_environment = process_runner.clean_environment

    def _measured_environment(workdir: Path) -> dict[str, str]:
        return {**_product_environment(workdir), _COVERAGE: os.environ[_COVERAGE]}

    process_runner.clean_environment = _measured_environment

PORT = 50123


@pytest.fixture(autouse=True)
def _real_database_files(django_db_blocker: pytest.FixtureRequest) -> Iterator[None]:
    """Tests use real SQLite files under tmp_path. The default database name is empty, so nothing else can."""
    with django_db_blocker.unblock():  # type: ignore[attr-defined]
        yield


@pytest.fixture(autouse=True)
def _fresh_resource_ledger() -> Iterator[None]:
    """The shared memory ledger is process-wide; no test may inherit another test's promises or open documents."""
    from core import memory_budget

    memory_budget.ledger.reset()
    yield
    memory_budget.ledger.reset()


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
