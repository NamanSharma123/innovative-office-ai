"""TEST-FORM-01..: the exact formula builder. Pure rules, so every test runs on any computer."""

from decimal import Decimal

import pytest
from test_pdf import Client, client  # noqa: F401

from engine import formulas
from engine.formulas import Condition, Spec

DATA = "Paper\t1200\tPending\nInk\t800\tPaid\nChairs\t5,400\tPending\nTea\t300\tPaid\nFiles\t1500\tPaid"


def _spec(function: str, *conditions: Condition, column: str = "B") -> Spec:
    return Spec(function, column, 2, 6, conditions)


@pytest.mark.parametrize(("spec", "formula"), [
    (_spec("sum"), "=SUM(B2:B6)"),
    (_spec("average"), "=AVERAGE(B2:B6)"),
    (_spec("count"), "=COUNT(B2:B6)"),
    (_spec("max"), "=MAX(B2:B6)"),
    (_spec("sum", Condition("C", "=", "Pending")), '=SUMIF(C2:C6,"Pending",B2:B6)'),
    (_spec("average", Condition("C", "=", "Paid")), '=AVERAGEIF(C2:C6,"Paid",B2:B6)'),
    (_spec("count", Condition("B", ">", "1000")), '=COUNTIF(B2:B6,">1000")'),
    (_spec("sum", Condition("C", "=", "Paid"), Condition("B", ">", "500")),
     '=SUMIFS(B2:B6,C2:C6,"Paid",B2:B6,">500")'),
    (_spec("count", Condition("C", "=", "Paid"), Condition("B", "<", "1000")),
     '=COUNTIFS(C2:C6,"Paid",B2:B6,"<1000")'),
    (_spec("min", Condition("C", "<>", "Paid")), '=MINIFS(B2:B6,C2:C6,"<>Paid")'),
])
def test_formulas_have_the_exact_standard_form(spec: Spec, formula: str) -> None:
    """TEST-FORM-01"""
    assert formulas.build(spec) == formula


@pytest.mark.parametrize(("spec", "expected"), [
    (_spec("sum"), "9200"), (_spec("average"), "1840"), (_spec("count"), "5"), (_spec("max"), "5400"),
    (_spec("sum", Condition("C", "=", "Pending")), "6600"),
    (_spec("count", Condition("B", ">", "1000")), "3"),
    (_spec("sum", Condition("C", "=", "paid"), Condition("B", ">", "500")), "2300"),
    (_spec("count", Condition("C", "=", "Paid"), Condition("B", "<", "1000")), "2"),
    (_spec("min", Condition("C", "=", "Pending")), "1200"),
])
def test_results_on_sample_rows_match_the_known_answers(spec: Spec, expected: str) -> None:
    """TEST-FORM-02: the cases the language model got wrong in about half of the trials, now exact."""
    assert formulas.evaluate(spec, formulas.parse_sample(DATA)) == Decimal(expected)


def test_text_cannot_leave_its_quotes_or_become_a_formula() -> None:
    """TEST-FORM-03: a quote is doubled; a value that looks like a formula stays text inside quotes."""
    made = formulas.build(_spec("sum", Condition("C", "=", 'x"),0)+SUM(A1:A9)+IF(1,"')))
    assert made == '=SUMIF(C2:C6,"x""),0)+SUM(A1:A9)+IF(1,""",B2:B6)'
    assert made.count('"') % 2 == 0
    assert formulas.build(_spec("count", Condition("C", "=", "=HYPERLINK(1)"))) == '=COUNTIF(C2:C6,"=HYPERLINK(1)")'


@pytest.mark.parametrize("spec", [
    Spec("exec", "B", 2, 6), Spec("sum", "B1", 2, 6), Spec("sum", "", 2, 6), Spec("sum", "ZZZZ", 2, 6),
    Spec("sum", "XFE", 2, 6), Spec("sum", "B", 0, 6), Spec("sum", "B", 9, 2), Spec("sum", "B", 2, 2_000_000),
    Spec("sum", "B", 2, 6, (Condition("C", "LIKE", "x"),)),
    Spec("sum", "B", 2, 6, (Condition("C", "=", ""),)),
    Spec("sum", "B", 2, 6, (Condition("C", "=", "a" + chr(10) + "b"),)),
    Spec("sum", "B", 2, 6, (Condition("C", "=", "x" * 101),)),
    Spec("sum", "B", 2, 6, tuple(Condition("C", "=", "x") for _ in range(4))),
])
def test_invalid_requests_are_refused(spec: Spec) -> None:
    """TEST-FORM-04"""
    with pytest.raises(formulas.FormulaError):
        formulas.build(spec)


def test_sample_rows_edge_cases() -> None:
    """TEST-FORM-05: nothing qualifying, text in a number column, ragged rows, too many rows, ordering of text."""
    sample = formulas.parse_sample("a\t10\nb\tn/a\nc")
    assert formulas.evaluate(_spec("sum"), sample) == Decimal(10)
    assert formulas.evaluate(_spec("average", Condition("A", "=", "zzz")), sample) is None
    assert formulas.evaluate(_spec("count", Condition("A", ">", "a")), sample) == Decimal(0)
    with pytest.raises(formulas.FormulaError):
        formulas.parse_sample("   " + chr(10) + " ")
    with pytest.raises(formulas.FormulaError):
        formulas.parse_sample("x" + chr(10) + ("x" + chr(10)) * 2_001)


def test_the_api_builds_checks_and_refuses(client: Client) -> None:  # noqa: F811
    """TEST-FORM-06: through the real local server, with the launch token."""
    body = {"function": "sum", "column": "b", "first_row": 2, "last_row": 6,
            "conditions": [{"column": "c", "operator": "=", "value": "Pending"}], "sample": DATA}
    status, reply = client.call("POST", "/api/v1/formulas/build/", body)
    assert status == 200 and reply["formula"] == '=SUMIF(C2:C6,"Pending",B2:B6)'
    assert reply["result"] == "6600" and reply["sample_rows"] == 5 and "Pending" in reply["explanation"]
    status, reply = client.call("POST", "/api/v1/formulas/build/", {**body, "sample": ""})
    assert status == 200 and reply["result"] is None
    for bad in ({**body, "function": "exec"}, {**body, "extra": 1}, {**body, "first_row": 9},
                {**body, "conditions": [{"column": "C", "operator": "=", "value": "x"}] * 4},
                {**body, "sample": "x" + chr(10) + ("x" + chr(10)) * 2_001}):
        assert client.call("POST", "/api/v1/formulas/build/", bad)[0] == 400


def test_counta_share_and_separator_rules() -> None:
    """TEST-FORM-10: COUNTA, the share-of-total form, the semicolon separator and their refusals."""
    paid = (Condition("C", "=", "Paid"),)
    assert formulas.build(Spec("counta", "C", 2, 6)) == "=COUNTA(C2:C6)"
    assert formulas.build(Spec("share", "B", 2, 6, paid)) == '=SUMIF(C2:C6,"Paid",B2:B6)/SUM(B2:B6)'
    assert formulas.build(Spec("sum", "B", 2, 6, (), ";")) == "=SUM(B2:B6)"
    assert ";" in formulas.build(Spec("sum", "B", 2, 6, paid, ";"))
    for bad, code in (
        (Spec("share", "B", 2, 6), "share_needs_condition"), (Spec("sum", "B", 2, 6, (), "|"), "bad_separator"),
    ):
        with pytest.raises(formulas.FormulaError) as raised:
            formulas.check(bad)
        assert code in repr(raised.value.args)
