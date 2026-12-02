"""Do macros survive a real LibreOffice edit-and-save with macros DISABLED? (addendum 001, "never silently remove")

Measured with real LibreOffice on synthetic documents. The result is recorded as evidence; the assertions state what
must hold for the save-back guard to be usable. LibreOffice cannot author VBA projects, so for OOXML only the
macro-enabled container is exercised (no VBA project exists to preserve): see docs/testing/macro-compatibility.md.
"""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from test_engine_real import ENGINE, HINDI, fixture
from test_validator_macros import macro_files  # noqa: F401 - a fixture

from engine.profile import SETTINGS
from engine.validator import validate_file
from engine.workcopy import _macro_signature

pytestmark = pytest.mark.skipif(ENGINE.state != "available", reason="NOT RUN: supported LibreOffice not installed")
KIND = {"ods": "sheets", "odt": "writer", "odp": "slides", "xlsm": "sheets", "docm": "writer", "pptm": "slides"}
EVIDENCE: list[dict[str, Any]] = []


@pytest.fixture(scope="module", autouse=True)
def save_evidence(tmp_path_factory: pytest.TempPathFactory) -> Any:
    yield
    folder = Path(os.environ.get("IOAI_NATIVE_REPORT_DIR") or tmp_path_factory.mktemp("evidence"))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "macro-roundtrip.json").write_text(json.dumps(EVIDENCE, indent=1), encoding="utf-8")


@pytest.mark.parametrize("suffix", list(KIND))
def test_libreoffice_saves_a_macro_document_without_losing_its_macros(
    macro_files: Path, tmp_path: Path, suffix: str  # noqa: F811
) -> None:
    """TEST-MAC-20"""
    path = tmp_path / f"round.{suffix}"
    path.write_bytes((macro_files / f"macro.{suffix}").read_bytes())
    before = validate_file(path, allow_macros=True)
    assert before.accepted, before.findings
    outcome = fixture(tmp_path, "edit_save_reopen", SETTINGS, path=str(path), kind=KIND[suffix], text=HINDI)
    after = validate_file(path, allow_macros=True)
    same = _macro_signature(after.macros) == _macro_signature(before.macros)
    EVIDENCE.append({
        "format": suffix, "edit_saved": outcome.get("saved"), "accepted_after": after.accepted,
        "macro_parts_before": [(p["name"], p["size"]) for p in before.macros["parts"]],
        "macro_parts_after": [(p["name"], p["size"]) for p in after.macros["parts"]],
        "events_before": before.macros["events"], "events_after": after.macros["events"],
        "byte_identical": same, "findings_after": [f.code for f in after.findings],
    })
    assert outcome["saved"] is True and after.accepted, after.findings
    assert same, "LibreOffice changed or dropped the macro parts: the save-back guard would block this save"
