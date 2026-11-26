"""The traceability matrix must not claim results it cannot back."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = {"PASS", "FAIL", "NOT RUN"}


def rows() -> list[list[str]]:
    text = (ROOT / "docs/inspection/traceability.md").read_text(encoding="utf-8")
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in text.splitlines()
        if line.startswith("| R-")
    ]


def test_rows_are_well_formed_and_backed() -> None:
    """TEST-GOV-03"""
    table = rows()
    assert table
    assert len({row[0] for row in table}) == len(table), "duplicate requirement id"
    for row in table:
        assert len(row) == 8, row
        requirement, _, ref, task, test_id, result, artifact, owner = row
        assert ref and owner and re.fullmatch(r"P[1-6](-\d{2})?", task), requirement
        assert re.fullmatch(r"TEST-[A-Z]+-\d{2}", test_id), requirement
        assert result in RESULTS, requirement
        if result == "PASS":
            assert artifact and (ROOT / artifact).is_file(), f"{requirement}: PASS without artifact"
