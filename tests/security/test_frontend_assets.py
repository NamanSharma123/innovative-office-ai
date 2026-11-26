"""The built UI must not load anything remote (static check; not a network capture)."""

import re
from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[2] / "apps/frontend/dist"
# Attribute, CSS and import forms that cause a fetch. Inert URL strings in libraries are not matched.
REMOTE_LOADS = re.compile(
    r"""(?:\b(?:src|href|action)\s*=\s*["']|url\(\s*["']?|@import\s+["']|\bimport\(\s*["'])(?:https?:)?//""",
    re.IGNORECASE,
)


def test_pattern_detects_remote_loads() -> None:
    for sample in ('<script src="https://x.test/a.js">', "url(//x.test/f.woff2)", '@import "http://x.test/a.css"'):
        assert REMOTE_LOADS.search(sample), sample


def test_built_assets_have_no_remote_loads() -> None:
    """TEST-UI-03"""
    if not (DIST / "index.html").is_file():
        pytest.skip("NOT RUN: build the frontend first")
    for path in DIST.rglob("*"):
        if path.suffix in {".html", ".css", ".js"}:
            assert not REMOTE_LOADS.search(path.read_text(encoding="utf-8")), path.name
