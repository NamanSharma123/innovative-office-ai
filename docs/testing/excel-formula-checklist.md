# Microsoft Excel compatibility checklist for the formula builder

Status: **NOT RUN.** Nothing here has been tested in Excel. LibreOffice results are in `tests/engine/test_formulas_engine.py`.

Use Microsoft Excel 2019 or newer. Put these rows in A2:C6 (header in row 1), then in each cell F1..F17 type the formula from the
builder with the settings shown, using the argument separator your Excel expects (comma for English settings, semicolon for
decimal-comma settings).

| Item | Amount | Status |
|---|---|---|
| Paper | 1200 | Pending |
| Ink | 800 | Paid |
| Chairs | 5400 | Pending |
| Tea | 300 | Paid |
| Files | 1500 | Paid |

Expected values (the builder's own sample calculation, B = amount, C = status):

| Builder choice | Expected |
|---|---|
| Add up B2:B6 | 9200 |
| Average B2:B6 | 1840 |
| Count B2:B6 | 5 |
| Count filled cells C2:C6 | 5 |
| Smallest / Largest B2:B6 | 300 / 5400 |
| Add up B where C is Pending | 6600 |
| Average B where C is Paid | 866.666667 |
| Count B where B is greater than 1000 | 3 |
| Add up B where C is Paid and B is greater than 500 | 2300 |
| Smallest B where C is Pending (MINIFS) | 1200 |
| Largest B where C is not Pending (MAXIFS) | 1500 |
| Share of the total where C is Pending | 0.717391 |

Record for each: the formula typed, the result shown, PASS or FAIL, the Excel version and the language/region setting.
MINIFS and MAXIFS need Excel 2019 or Microsoft 365; in older versions they show #NAME? and that is a FAIL to report, not to fix.
Also check: a text value containing a double quote (`say "hi"`) is matched as plain text and runs nothing.
