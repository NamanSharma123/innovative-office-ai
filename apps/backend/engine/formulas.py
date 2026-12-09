"""Exact spreadsheet formulas for the common summing, counting, averaging and share-of-total questions. No model is
involved.

The formula is assembled from checked parts (a function, column letters, row numbers, comparison operators and quoted
text), so what a person types can never become part of the formula's structure. The result on sample rows is worked out
here, by a small evaluator of its own that supports only what `build` produces: nothing is ever evaluated as code.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

MAX_ROW = 1_048_576
MAX_CONDITIONS = 3
MAX_TEXT = 100
MAX_SAMPLE_ROWS = 2_000

FUNCTIONS = {
    "sum": "adds up", "average": "averages", "count": "counts", "min": "finds the smallest of",
    "max": "finds the largest of", "counta": "counts the filled cells of",
    "share": "works out the share of the total of",
}
# The character between a function's arguments. Excel and LibreOffice use a comma in English settings and a semicolon in
# settings whose decimal mark is a comma (for example German or French). Function names stay English in both forms.
SEPARATORS = (",", ";")
OPERATORS = {"=": "is", "<>": "is not", ">": "is greater than", ">=": "is at least", "<": "is less than",
             "<=": "is at most"}
_COLUMN = re.compile(r"[A-Z]{1,3}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class FormulaError(ValueError):
    """The request cannot be turned into a formula. `code` is a fixed identifier."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Condition:
    column: str
    operator: str
    value: str


@dataclass(frozen=True)
class Spec:
    function: str
    column: str
    first_row: int
    last_row: int
    conditions: tuple[Condition, ...] = ()
    separator: str = ","


def _column_number(letters: str) -> int:
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number


def check(spec: Spec) -> None:
    if spec.function not in FUNCTIONS:
        raise FormulaError("unknown_function")
    if spec.separator not in SEPARATORS:
        raise FormulaError("bad_separator")
    if spec.function == "share" and not spec.conditions:
        raise FormulaError("share_needs_condition")
    columns = [spec.column, *(condition.column for condition in spec.conditions)]
    if not all(_COLUMN.fullmatch(column) for column in columns) or any(_column_number(c) > 16_384 for c in columns):
        raise FormulaError("bad_column")
    if not (1 <= spec.first_row <= spec.last_row <= MAX_ROW):
        raise FormulaError("bad_rows")
    if len(spec.conditions) > MAX_CONDITIONS:
        raise FormulaError("too_many_conditions")
    for condition in spec.conditions:
        if condition.operator not in OPERATORS:
            raise FormulaError("bad_operator")
        if not condition.value.strip() or len(condition.value) > MAX_TEXT or _CONTROL.search(condition.value):
            raise FormulaError("bad_value")


def _range(column: str, spec: Spec) -> str:
    return f"{column}{spec.first_row}:{column}{spec.last_row}"


def _criterion(condition: Condition) -> str:
    value = condition.value.strip()
    # A quote inside the text is doubled, so it cannot end the text early.
    quoted = value.replace('"', '""')
    return f'"{quoted}"' if condition.operator == "=" else f'"{condition.operator}{quoted}"'


def build(spec: Spec) -> str:
    check(spec)
    comma = spec.separator
    target = _range(spec.column, spec)
    pairs = comma.join(f"{_range(c.column, spec)}{comma}{_criterion(c)}" for c in spec.conditions)
    if spec.function == "share":
        # The part that meets the conditions, divided by the total of the same column.
        if len(spec.conditions) == 1:
            only = spec.conditions[0]
            part = f"SUMIF({_range(only.column, spec)}{comma}{_criterion(only)}{comma}{target})"
        else:
            part = f"SUMIFS({target}{comma}{pairs})"
        return f"={part}/SUM({target})"
    name = {"counta": "COUNTA"}.get(spec.function, spec.function.upper())
    if not spec.conditions:
        return f"={name}({target})"
    if spec.function in ("min", "max"):
        # MINIFS and MAXIFS exist in current Excel and LibreOffice.
        return f"={name}IFS({target}{comma}{pairs})"
    if spec.function in ("count", "counta"):
        # With conditions both count the rows that meet them.
        if len(spec.conditions) == 1:
            only = spec.conditions[0]
            return f"=COUNTIF({_range(only.column, spec)}{comma}{_criterion(only)})"
        return f"=COUNTIFS({pairs})"
    if len(spec.conditions) == 1:
        only = spec.conditions[0]
        return f"={name}IF({_range(only.column, spec)}{comma}{_criterion(only)}{comma}{target})"
    return f"={name}IFS({target}{comma}{pairs})"


def explain(spec: Spec) -> str:
    check(spec)
    what = f"{FUNCTIONS[spec.function]} the values in column {spec.column}, rows {spec.first_row} to {spec.last_row}"
    if spec.function in ("count", "counta"):
        kind = "with a number" if spec.function == "count" else "that are not empty"
        what = f"counts the rows {spec.first_row} to {spec.last_row} {kind} in column {spec.column}"
        if spec.conditions:
            what = f"counts the rows {spec.first_row} to {spec.last_row}"
    if spec.function == "share":
        what = (
            f"works out what share of the total of column {spec.column}, rows {spec.first_row} to {spec.last_row}, is"
        )
    if not spec.conditions:
        return f"This {what}."
    rules = " and ".join(f'column {c.column} {OPERATORS[c.operator]} "{c.value.strip()}"' for c in spec.conditions)
    if spec.function == "share":
        return f"This {what} in the rows where {rules}. Format the cell as a percentage to read it as one."
    return f"This {what}, only where {rules}."


# -- the result on sample rows ---------------------------------------------------------------------------------------


def _number(text: str) -> Decimal | None:
    cleaned = text.strip().replace(",", "") if re.fullmatch(r"\s*-?[\d,]+(\.\d+)?\s*", text) else text.strip()
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def parse_sample(text: str) -> dict[str, list[str]]:
    """Columns A, B, C... from rows pasted out of a sheet (tab, semicolon or bar separated)."""
    rows = [line for line in text.replace("\r", "").split("\n") if line.strip()]
    if not rows or len(rows) > MAX_SAMPLE_ROWS:
        raise FormulaError("bad_sample")
    columns: dict[str, list[str]] = {}
    for row in rows:
        separator = "\t" if "\t" in row else ";" if ";" in row else "|" if "|" in row else None
        cells = row.split(separator) if separator else [row]
        if len(cells) > 52:
            raise FormulaError("bad_sample")
        for index in range(len(cells)):
            letter = chr(65 + index) if index < 26 else "A" + chr(65 + index - 26)
            columns.setdefault(letter, [])
        for letter in columns:
            position = _column_number(letter) - 1
            columns[letter].append(cells[position].strip() if position < len(cells) else "")
    return columns


def _matches(cell: str, condition: Condition) -> bool:
    wanted = condition.value.strip()
    left, right = _number(cell), _number(wanted)
    if left is not None and right is not None:
        a: Decimal | str = left
        b: Decimal | str = right
    else:
        a, b = cell.strip().casefold(), wanted.casefold()
        if condition.operator not in ("=", "<>"):
            return False
    return {
        "=": a == b, "<>": a != b, ">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b,  # type: ignore[operator]
    }[condition.operator]


def evaluate(spec: Spec, sample: dict[str, list[str]]) -> Decimal | None:
    """The formula's result on the pasted rows (the first pasted row is `first_row`). None if nothing qualifies."""
    check(spec)
    count = len(next(iter(sample.values()), []))
    chosen = [
        index for index in range(min(count, spec.last_row - spec.first_row + 1))
        if all(_matches(sample.get(c.column, [""] * count)[index], c) for c in spec.conditions)
    ]
    cells = sample.get(spec.column, [""] * count)
    numbers = [value for index in chosen if (value := _number(cells[index])) is not None]
    if spec.function == "count":
        return Decimal(len(numbers)) if not spec.conditions else Decimal(len(chosen))
    if spec.function == "counta":
        return Decimal(len(chosen) if spec.conditions else sum(1 for index in chosen if cells[index].strip()))
    if spec.function == "share":
        everything = [
            value for index in range(min(count, spec.last_row - spec.first_row + 1))
            if (value := _number(cells[index])) is not None
        ]
        total = sum(everything, Decimal(0))
        return sum(numbers, Decimal(0)) / total if total else None
    if not numbers:
        return None
    return {"sum": sum(numbers, Decimal(0)), "average": sum(numbers, Decimal(0)) / len(numbers),
            "min": min(numbers), "max": max(numbers)}[spec.function]
