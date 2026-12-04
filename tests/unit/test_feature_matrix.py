"""The feature verification matrix uses only its defined values and claims no PASS without evidence."""

from pathlib import Path

MATRIX = Path(__file__).resolve().parents[2] / "docs" / "FEATURE-VERIFICATION-MATRIX.md"
VALUES = {"PASS", "PARTIAL", "FAIL", "BLOCKED", "NOT TESTED"}


def feature_rows() -> list[list[str]]:
    rows: list[list[str]] = []
    in_phase = False
    for line in MATRIX.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            in_phase = line.startswith("## Phase")
        elif in_phase and line.startswith("|") and not line.startswith(("| Feature", "|---")):
            rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


def test_every_row_is_complete_and_consistent() -> None:
    rows = feature_rows()
    assert len(rows) >= 19
    for row in rows:
        assert len(row) == 6, row
        name, implemented, working, verified, evidence, _ = row
        assert {implemented, working, verified} <= VALUES, name
        if "PASS" in (implemented, working, verified):
            assert evidence not in ("", "-"), name
        if implemented == "FAIL":
            assert "PASS" not in (working, verified), name
        if verified == "PASS":
            assert implemented == working == "PASS", name
