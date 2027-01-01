"""Which typed formulas may reach the engine: known functions, cells of the open workbook, numbers and quoted text.

A formula is split into tokens and every token must be known. There is no way to name a file, an address on the
internet, another program or a macro: those functions are not in the list, and their punctuation is not a token.
"""
# ruff: noqa: E501 - XML fragments and tables read better on one line

from __future__ import annotations

import re

FUNCTIONS = frozenset(["SUM", "AVERAGE", "COUNT", "COUNTA", "COUNTBLANK", "MIN", "MAX", "PRODUCT", "SUMPRODUCT", "SUMIF", "SUMIFS", "COUNTIF", "COUNTIFS", "AVERAGEIF", "AVERAGEIFS", "MINIFS", "MAXIFS", "SUBTOTAL", "MEDIAN", "MODE", "LARGE", "SMALL", "RANK", "STDEV", "VAR", "ROUND", "ROUNDUP", "ROUNDDOWN", "CEILING", "FLOOR", "INT", "TRUNC", "MOD", "ABS", "SIGN", "SQRT", "POWER", "EXP", "LN", "LOG", "LOG10", "PI", "SIN", "COS", "TAN", "ASIN", "ACOS", "ATAN", "RADIANS", "DEGREES", "GCD", "LCM", "FACT", "QUOTIENT", "EVEN", "ODD", "IF", "IFS", "AND", "OR", "NOT", "XOR", "TRUE", "FALSE", "IFERROR", "IFNA", "SWITCH", "CHOOSE", "ISBLANK", "ISNUMBER", "ISTEXT", "ISERROR", "ISNA", "ISEVEN", "ISODD", "VLOOKUP", "HLOOKUP", "XLOOKUP", "LOOKUP", "INDEX", "MATCH", "XMATCH", "ROW", "ROWS", "COLUMN", "COLUMNS", "TRANSPOSE", "UNIQUE", "SORT", "FILTER", "CONCATENATE", "CONCAT", "TEXTJOIN", "LEFT", "RIGHT", "MID", "LEN", "UPPER", "LOWER", "PROPER", "TRIM", "CLEAN", "SUBSTITUTE", "REPLACE", "FIND", "SEARCH", "TEXT", "VALUE", "REPT", "EXACT", "CHAR", "CODE", "UNICHAR", "UNICODE", "FIXED", "T", "N", "TODAY", "NOW", "DATE", "TIME", "YEAR", "MONTH", "DAY", "HOUR", "MINUTE", "SECOND", "WEEKDAY", "WEEKNUM", "EDATE", "EOMONTH", "DATEDIF", "DAYS", "NETWORKDAYS", "WORKDAY", "DATEVALUE", "TIMEVALUE", "YEARFRAC", "PMT", "IPMT", "PPMT", "PV", "FV", "NPER", "RATE", "NPV", "IRR", "SLN", "DB", "DDB", "EFFECT", "NOMINAL"])
_TOKEN = re.compile(
    r"""(?P<space>\ +)
    |(?P<text>"(?:[^"]|"")*")
    |(?P<sheet>(?:'[A-Za-z0-9_\ \u0900-\u097f-]{1,31}'|[A-Za-z0-9_\u0900-\u097f]{1,31})!)
    |(?P<function>[A-Z][A-Z0-9]*)(?=\()
    |(?P<cell>\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}(?![A-Za-z0-9_(]))
    |(?P<column>\$?[A-Z]{1,3}:\$?[A-Z]{1,3}(?![A-Za-z0-9_(]))
    |(?P<number>[0-9]+(?:\.[0-9]+)?(?:E[+-]?[0-9]{1,3})?%?|\.[0-9]+)
    |(?P<word>[A-Za-z_\u0900-\u097f][A-Za-z0-9_\u0900-\u097f]{0,40})
    |(?P<sign><>|<=|>=|[-+*/^&=<>(),;:%{}])""", re.VERBOSE)


def check(text: str, sheets: list[str], names: list[str]) -> str:
    """The formula in one spelling, or ValueError. `names` are the named ranges of this workbook."""
    if not 2 <= len(text) <= 1000 or not text.startswith("="):
        raise ValueError("not a formula")
    # Function and cell names are written in capitals; text in quotation marks stays as it is.
    parts = re.split(r'("(?:[^"]|"")*")', text[1:])
    known = {name.casefold(): name for name in names}
    listed = {name.casefold() for name in sheets}
    out, depth, place = "=", 0, 0
    source = "".join(part if index % 2 else re.sub(r"'[^']*'!|[A-Za-z$][A-Za-z0-9$]*(?=[^A-Za-z0-9_$\u0900-\u097f!]|$)", _capitals(known), part)
                     for index, part in enumerate(parts))
    while place < len(source):
        match = _TOKEN.match(source, place)
        if not match:
            raise ValueError("unknown sign")
        kind, value = str(match.lastgroup), match[0]
        if kind == "function" and value not in FUNCTIONS:
            raise ValueError("unknown function")
        if kind == "sheet" and value[:-1].strip("'").casefold() not in listed:
            raise ValueError("unknown worksheet")
        if kind == "word" and value.casefold() not in known and value not in ("TRUE", "FALSE"):
            raise ValueError("unknown name")
        if kind == "sign":
            depth += (value in "({") - (value in ")}")
            if depth < 0 or depth > 30:
                raise ValueError("brackets")
        out += value
        place = match.end()
    if depth:
        raise ValueError("brackets")
    return out


def _capitals(known: dict[str, str]):  # type: ignore[no-untyped-def]
    def change(match: re.Match[str]) -> str:
        word = match[0]
        if word.startswith("'") or word.casefold() in known:
            return known.get(word.casefold(), word)
        return word.upper()

    return change
