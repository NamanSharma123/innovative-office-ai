"""The application can say which source commit it was built from (TEST-BUILD-01..04)."""

import json
import sys
from pathlib import Path

import pytest

from core import build_info

COMMIT = "4f796726f9e4fad43f9ad679655764c4d78d1d4d"


@pytest.fixture()
def packaged(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    return tmp_path / "build_info.json"


def test_a_run_from_source_says_it_is_not_a_packaged_build(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    assert build_info.read()["commit"] == ""
    assert "not a packaged build" in build_info.read()["label"]


def test_a_packaged_build_reports_its_commit_and_time(packaged: Path) -> None:
    packaged.write_text(json.dumps({"commit": COMMIT, "dirty": False, "built_at": "2026-12-22T10:00:00Z"}))
    assert build_info.read()["label"] == "4f79672, built 2026-12-22"


def test_uncommitted_changes_are_stated(packaged: Path) -> None:
    packaged.write_text(json.dumps({"commit": COMMIT, "dirty": True, "built_at": "2026-12-22T10:00:00Z"}))
    assert "uncommitted changes" in build_info.read()["label"]


@pytest.mark.parametrize("content", [
    "not json", "[]", json.dumps({"commit": "abc", "dirty": False, "built_at": "x"}),
    json.dumps({"commit": COMMIT, "dirty": "no", "built_at": "x"}), json.dumps({"commit": COMMIT}),
    json.dumps({"commit": COMMIT.upper(), "dirty": False, "built_at": "x"}),
])
def test_a_damaged_or_forged_record_is_not_believed(packaged: Path, content: str) -> None:
    packaged.write_text(content)
    assert build_info.read()["commit"] == ""
