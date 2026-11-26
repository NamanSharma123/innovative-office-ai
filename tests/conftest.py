"""Shared fixtures: a configured launch session that is always torn down."""

from collections.abc import Iterator

import pytest

from core import runtime

PORT = 50123


@pytest.fixture
def session() -> Iterator[runtime.Session]:
    active = runtime.Session(port=PORT, token=runtime.new_token())
    runtime.configure(active)
    yield active
    runtime.configure(None)
