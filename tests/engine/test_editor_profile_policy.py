"""TEST-VEIS-17: which LibreOffice profile settings the restricted editor relaxes, and nothing more (ADR 0005)."""

from pathlib import Path

import pytest
from test_formulas_engine import workbook
from test_validator import codes, modified

from engine.profile import EDITOR_SETTINGS, SETTINGS, write_hardened_profile
from engine.validator import validate_file


def test_only_embedded_content_differs_from_the_hardened_profile() -> None:
    changed = [(name, old, new) for (_, name, old), (_, _, new) in zip(SETTINGS, EDITOR_SETTINGS, strict=True)
               if old != new]
    assert changed == [("DisableActiveContent", "true", "false")]


def test_a_profile_that_already_has_the_strict_value_is_overwritten(tmp_path: Path) -> None:
    """A seeded profile keeps the preferences we do not write, so the editor's value must be written explicitly."""
    write_hardened_profile(tmp_path)  # strict, as a template made by the headless engine would have it
    target = write_hardened_profile(tmp_path, EDITOR_SETTINGS)
    text = (target / "user" / "registrymodifications.xcu").read_text(encoding="utf-8")
    assert text.count('oor:name="DisableActiveContent"') == 1
    assert 'oor:name="DisableActiveContent" oor:op="fuse"><value>false</value>' in text
    assert 'oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value>' in text


@pytest.mark.parametrize("part", ["xl/externalLinks/externalLink1.xml", "xl/embeddings/oleObject1.bin"])
def test_what_the_relaxed_setting_would_activate_is_refused_before_opening(tmp_path: Path, part: str) -> None:
    """The validator is the control for DDE and OLE files: an Excel DDE link and an embedded OLE object are refused."""
    source = tmp_path / "book.xlsx"
    workbook(source, [])
    content = (
        b'<externalLink xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        b'<ddeLink ddeService="cmd" ddeTopic="x"/></externalLink>'
        if part.endswith(".xml") else b"x"
    )
    result = validate_file(modified(source, tmp_path / "bad.xlsx", add={part: content}))
    assert codes(result) & {"external_data", "embedded_object"}, result.findings
