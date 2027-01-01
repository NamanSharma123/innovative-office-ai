"""The templates that ship with the application, written here and never downloaded.

Text in [square brackets] is for the user to replace. Every number is zero or a stated assumption; nothing is invented.
Formulas are fixed text of this file. The view sends only the identifier of a template.
"""

# ruff: noqa: E501 - the texts and table rows of the templates read better on one line
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

BLUE, GREEN, RUST, GREY = "1F4E8C", "1E7145", "B7472A", "5A6272"

# ---- Writer ----------------------------------------------------------------------------------------------------------

# A document is a list of blocks: (kind, content...). Kinds: name, subtitle, banner, right, p, h, list, grid, facts,
# sign, centre, big, rule.
Block = tuple[Any, ...]

_ADDRESS = "[Your name]\n[Address line]\n[City, PIN code]\n[Phone] | [Email]"
_TO = "[Recipient name]\n[Designation]\n[Organisation]\n[Address]"

WRITER: dict[str, list[Block]] = {
    "resume": [
        ("name", "[Your full name]"), ("subtitle", "[Job title you are applying for]"),
        ("p", "[Phone] | [Email] | [City]"), ("rule",),
        ("h", "Profile"), ("p", "[Two or three lines about your experience and what you do best.]"),
        ("h", "Experience"),
        ("facts", [("[Month year] to [Month year]", "[Job title], [Company]\n[What you achieved, with a number if you have one]"),
                   ("[Month year] to [Month year]", "[Job title], [Company]\n[What you achieved]")]),
        ("h", "Education"), ("facts", [("[Year]", "[Degree or course], [College or board], [Marks or grade]"),
                                       ("[Year]", "[Degree or course], [College or board], [Marks or grade]")]),
        ("h", "Skills"), ("list", ["[Skill]", "[Skill]", "[Skill]"]),
        ("h", "Languages"), ("p", "[Language], [Language]"),
    ],
    "cover-letter": [
        ("right", _ADDRESS), ("p", "[Date]"), ("p", _TO),
        ("h", "Application for the position of [Job title]"), ("p", "Dear [Recipient name],"),
        ("p", "I am writing to apply for the position of [Job title], which I saw in [where you saw it]."),
        ("p", "In my work at [Company] I [your most relevant experience]. This has prepared me to [what the job needs]."),
        ("p", "I would like to join [Organisation] because [your reason]."),
        ("p", "My resume is enclosed. I would be glad to discuss the position with you."),
        ("sign", "Yours sincerely,", "[Your name]"),
    ],
    "application": [
        ("p", "To\n" + _TO), ("p", "Date: [Date]"), ("h", "Subject: Application for [purpose]"), ("p", "Respected Sir or Madam,"),
        ("p", "I, [your name], [class, department or address], request you to [what you are asking for]."),
        ("p", "The reason is [your reason]. The dates concerned are [from date] to [to date]."),
        ("p", "I shall be grateful if you approve this request."),
        ("h", "Enclosures"), ("list", ["[Document]", "[Document]"]),
        ("sign", "Yours faithfully,", "[Your name]\n[Roll number, employee number or phone]"),
    ],
    "business-letter": [
        ("banner", "[Company name]", "[Address] | [Phone] | [Email]"), ("p", "Reference: [Number]\nDate: [Date]"), ("p", _TO),
        ("h", "Subject: [Subject]"), ("p", "Dear [Recipient name],"),
        ("p", "[Say in the first line why you are writing.]"), ("p", "[Give the details the reader needs.]"),
        ("p", "[Say what should happen next, and by when.]"),
        ("sign", "Yours sincerely,", "[Your name]\n[Designation]"),
    ],
    "government-letter": [
        ("centre", "[Name of the ministry or department]\n[Office and address]"), ("rule",),
        ("grid", [["No. [File number]", "Date: [Date]"]], "plain"),
        ("p", "To\n" + _TO), ("h", "Subject: [Subject]"), ("p", "Reference: [Letter number and date]"), ("p", "Sir or Madam,"),
        ("p", "1. I am directed to refer to the letter mentioned above and to say that [message]."),
        ("p", "2. [Further details.]"), ("p", "3. It is requested that [action] be completed by [date]."),
        ("sign", "Yours faithfully,", "[Name]\n[Designation]\n[Telephone]"),
        ("h", "Copy to"), ("list", ["[Office]", "[Office]"]),
    ],
    "invoice": [
        ("banner", "INVOICE", "[Your business name] | [Address] | GSTIN: [Number]"),
        ("grid", [["Bill to\n[Customer name]\n[Address]\nGSTIN: [Number]",
                   "Invoice number: [Number]\nDate: [Date]\nDue date: [Date]"]], "plain"),
        ("grid", [["No.", "Item or service", "Quantity", "Rate", "Amount"], ["1", "[Item]", "0", "0.00", "0.00"],
                  ["2", "[Item]", "0", "0.00", "0.00"], ["3", "[Item]", "0", "0.00", "0.00"],
                  ["", "", "", "Subtotal", "0.00"], ["", "", "", "Tax [rate]%", "0.00"], ["", "", "", "Total", "0.00"]], "table"),
        ("p", "Amount in words: [Amount in words]"), ("h", "Payment"),
        ("p", "Bank: [Bank name]\nAccount number: [Number]\nIFSC: [Code]"),
        ("p", "Amounts in this document are typed by you. For amounts that calculate themselves, use the Invoice register in Sheets."),
        ("sign", "For [Your business name]", "Authorised signatory"),
    ],
    "quotation": [
        ("banner", "QUOTATION", "[Your business name] | [Address] | [Phone]"),
        ("grid", [["To\n[Customer name]\n[Address]", "Quotation number: [Number]\nDate: [Date]\nValid until: [Date]"]], "plain"),
        ("grid", [["No.", "Item or service", "Quantity", "Rate", "Amount"], ["1", "[Item]", "0", "0.00", "0.00"],
                  ["2", "[Item]", "0", "0.00", "0.00"], ["", "", "", "Total", "0.00"]], "table"),
        ("h", "Terms"), ("list", ["Delivery: [Time]", "Payment: [Terms]", "Taxes: [Included or extra]"]),
        ("sign", "For [Your business name]", "[Name and designation]"),
    ],
    "agreement": [
        ("big", "AGREEMENT"), ("centre", "for [purpose of the agreement]"), ("rule",),
        ("p", "This agreement is made on [date] at [place] between:"),
        ("p", "1. [Name of the first party], of [address], called the First Party; and"),
        ("p", "2. [Name of the second party], of [address], called the Second Party."),
        ("h", "1. Work or subject"), ("p", "[What is agreed.]"),
        ("h", "2. Period"), ("p", "From [date] to [date]."),
        ("h", "3. Payment"), ("p", "[Amount], to be paid by [method] on [dates]."),
        ("h", "4. Ending the agreement"), ("p", "Either party may end this agreement with [number] days of written notice."),
        ("h", "5. Disputes"), ("p", "[How disputes are settled, and which courts have jurisdiction.]"),
        ("grid", [["First Party\n\n\n[Name]\nDate: [Date]", "Second Party\n\n\n[Name]\nDate: [Date]"],
                  ["Witness 1\n\n\n[Name and address]", "Witness 2\n\n\n[Name and address]"]], "plain"),
        ("p", "This is a general starting text and not legal advice. Have it checked before you sign."),
    ],
    "certificate": [
        ("centre", "[Name of the organisation]"), ("big", "CERTIFICATE"), ("centre", "of [achievement or participation]"),
        ("rule",), ("centre", "This is to certify that"), ("big", "[Name of the person]"),
        ("centre", "has successfully completed [course, event or work]\nheld from [date] to [date] at [place]."), ("rule",),
        ("grid", [["\n\n[Name]\n[Designation]", "\n\n[Name]\n[Designation]"]], "plain"), ("centre", "Certificate number: [Number]    Date: [Date]"),
    ],
    "notice": [
        ("centre", "[Name of the organisation]\n[Address]"), ("big", "NOTICE"),
        ("grid", [["Notice number: [Number]", "Date: [Date]"]], "plain"), ("h", "[Subject of the notice]"),
        ("p", "All [members, staff or students] are informed that [what is happening] on [date] at [time] in [place]."),
        ("p", "[What they need to do or bring.]"), ("p", "For questions, contact [name] at [phone]."),
        ("sign", "By order,", "[Name]\n[Designation]"),
    ],
    "notice-hindi": [
        ("centre", "[संस्था का नाम]\n[पता]"), ("big", "सूचना"),
        ("grid", [["सूचना संख्या: [संख्या]", "दिनांक: [दिनांक]"]], "plain"), ("h", "[सूचना का विषय]"),
        ("p", "सभी [सदस्यों, कर्मचारियों या विद्यार्थियों] को सूचित किया जाता है कि दिनांक [दिनांक] को [समय] बजे [स्थान] में [कार्यक्रम] होगा।"),
        ("p", "[उन्हें क्या करना है या क्या लाना है।]"), ("p", "अधिक जानकारी के लिए [नाम] से [फ़ोन] पर संपर्क करें।"),
        ("sign", "आज्ञा से,", "[नाम]\n[पद]"),
    ],
    "meeting-minutes": [
        ("banner", "MINUTES OF THE MEETING", "[Name of the meeting]"),
        ("facts", [("Date and time", "[Date], [start time] to [end time]"), ("Place", "[Place]"), ("Chaired by", "[Name]"),
                   ("Present", "[Names]"), ("Absent", "[Names]")]),
        ("h", "Discussion and decisions"),
        ("grid", [["No.", "Subject", "Discussion", "Decision"], ["1", "[Subject]", "[Points]", "[Decision]"],
                  ["2", "[Subject]", "[Points]", "[Decision]"]], "table"),
        ("h", "Actions"), ("grid", [["Action", "Person", "Due date"], ["[Action]", "[Name]", "[Date]"],
                                    ["[Action]", "[Name]", "[Date]"]], "table"),
        ("p", "Next meeting: [Date, time and place]"), ("sign", "Minutes written by", "[Name]"),
    ],
    "report": [
        ("name", "[Title of the report]"), ("subtitle", "[Subtitle or period covered]"),
        ("p", "Prepared by: [Name]\nDate: [Date]"), ("rule",),
        ("h", "Summary"), ("p", "[The main result and what you recommend, in three or four lines.]"),
        ("h", "1. Introduction"), ("p", "[Why the report was written and what it covers.]"),
        ("h", "2. Findings"), ("p", "[What you found.]"),
        ("grid", [["Item", "Before", "After"], ["[Item]", "0", "0"], ["[Item]", "0", "0"]], "table"),
        ("h", "3. Conclusion"), ("p", "[What the findings mean.]"),
        ("h", "4. Recommendations"), ("list", ["[Recommendation]", "[Recommendation]"]),
    ],
    "letterhead": [
        ("banner", "[Organisation name]", "[What you do]"),
        ("p", "[Address] | [Phone] | [Email] | [Website]"), ("rule",), ("p", "Reference: [Number]\nDate: [Date]"),
        ("p", "[Write your letter here.]"), ("sign", "For [Organisation name]", "[Name]\n[Designation]"),
    ],
}


def _docx(blocks: list[Block], target: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH as ALIGN
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.2)
    section.top_margin = section.bottom_margin = Cm(2)
    normal = document.styles["Normal"]
    normal.font.name, normal.font.size = "Liberation Sans", Pt(11)
    normal.paragraph_format.space_after = Pt(8)
    colour = RGBColor.from_string(BLUE)

    def fill(cell: Any, value: str) -> None:
        shade = OxmlElement("w:shd")
        for name, setting in (("val", "clear"), ("color", "auto"), ("fill", value)):
            shade.set(qn("w:" + name), setting)
        cell._tc.get_or_add_tcPr().append(shade)

    def write(paragraph: Any, text: str, size: float = 11, bold: bool = False, tint: Any = None) -> None:
        run = paragraph.add_run(text)
        run.font.size, run.bold = Pt(size), bold
        # Hindi is a complex script: it takes its size and weight from settings of its own.
        run.font.cs_bold = bold
        complex_size = OxmlElement("w:szCs")
        complex_size.set(qn("w:val"), str(int(size * 2)))
        run._r.get_or_add_rPr().append(complex_size)
        if tint is not None:
            run.font.color.rgb = tint

    def line(paragraph: Any) -> None:
        borders = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for name, setting in (("val", "single"), ("sz", "8"), ("space", "1"), ("color", BLUE)):
            bottom.set(qn("w:" + name), setting)
        borders.append(bottom)
        paragraph._p.get_or_add_pPr().append(borders)

    def grid(rows: list[list[str]], look: str) -> None:
        table = document.add_table(rows=len(rows), cols=len(rows[0]))
        table.autofit = True
        if look != "plain":
            table.style = "Table Grid"
        for y, row in enumerate(rows):
            for x, text in enumerate(row):
                cell = table.cell(y, x)
                paragraph = cell.paragraphs[0]
                paragraph.paragraph_format.space_after = Pt(4 if look == "table" else 0)
                heading = look == "table" and y == 0
                if heading:
                    fill(cell, BLUE)
                if look == "facts" and x == 0:
                    fill(cell, "E8EEF7")
                write(paragraph, text, 10.5, heading or (look == "facts" and x == 0),
                      RGBColor(255, 255, 255) if heading else None)
        document.add_paragraph().paragraph_format.space_after = Pt(2)

    for kind, *content in blocks:
        if kind == "banner":
            table = document.add_table(rows=1, cols=1)
            cell = table.cell(0, 0)
            fill(cell, BLUE)
            write(cell.paragraphs[0], content[0], 20, True, RGBColor(255, 255, 255))
            write(cell.add_paragraph(), content[1], 10, False, RGBColor(255, 255, 255))
            document.add_paragraph().paragraph_format.space_after = Pt(2)
        elif kind in ("name", "big"):
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(4)
            write(paragraph, content[0], 26, True, colour)
            if kind == "big":
                paragraph.alignment = ALIGN.CENTER
        elif kind == "subtitle":
            write(document.add_paragraph(), content[0], 13, False, RGBColor.from_string(GREY))
        elif kind == "h":
            paragraph = document.add_heading(level=2)
            write(paragraph, content[0], 13, True, colour)
        elif kind == "rule":
            line(document.add_paragraph())
        elif kind == "list":
            for item in content[0]:
                document.add_paragraph(item, style="List Bullet").paragraph_format.space_after = Pt(2)
        elif kind == "facts":
            grid([list(pair) for pair in content[0]], "facts")
        elif kind == "grid":
            grid(content[0], content[1])
        elif kind == "sign":
            document.add_paragraph(content[0]).paragraph_format.space_before = Pt(14)
            document.add_paragraph("\n" + content[1])
        else:
            paragraph = document.add_paragraph(content[0])
            paragraph.alignment = {"right": ALIGN.RIGHT, "centre": ALIGN.CENTER}.get(kind, ALIGN.LEFT)
    document.save(str(target))


# ---- Sheets ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Table:
    title: str
    note: str
    widths: tuple[float, ...]
    # Rows from the third line of the sheet on. A cell is text, a number, or a formula that starts with "=".
    # "head" and "total" rows are drawn as such; "input" marks numbers the user is meant to change.
    rows: tuple[tuple[str, tuple[Any, ...]], ...]
    whole: bool = False  # counts and marks, shown without decimals


def _head(*cells: str) -> tuple[str, tuple[Any, ...]]:
    return ("head", cells)


def _row(*cells: Any) -> tuple[str, tuple[Any, ...]]:
    return ("row", cells)


def _total(*cells: Any) -> tuple[str, tuple[Any, ...]]:
    return ("total", cells)


def _register(name: str, party: str) -> Table:
    lines = tuple(_row("", "", "", 0, 18, f"=ROUND(D{n}*E{n}/100;2)", f"=D{n}+F{n}", "[Pending]") for n in range(4, 16))
    return Table(name, "Assumption: the tax rate in column E is an example. Type the rate that applies to each line.",
                 (2.6, 3, 4.6, 3, 2.2, 3, 3.2, 3),
                 (_head("Date", "Number", party, "Amount", "Tax %", "Tax", "Total", "Status"), *lines,
                  _total("Total", "", "", "=SUM(D4:D15)", "", "=SUM(F4:F15)", "=SUM(G4:G15)", "")))


SHEETS: dict[str, Table] = {
    "attendance-register": Table(
        "Attendance register", "Type P for present, A for absent and L for leave. The last columns count them.",
        (4.6, *(1.5,) * 7, 2.2, 2.2, 2.2),
        (_head("Name", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun", "Present", "Absent", "Leave"),
         *(_row(f"[Name {n - 3}]", *[""] * 7, *(f'=COUNTIF(B{n}:H{n};"{mark}")' for mark in "PAL")) for n in range(4, 16)),
         _total("Total", *[""] * 7, "=SUM(I4:I15)", "=SUM(J4:J15)", "=SUM(K4:K15)")), True),
    "salary-sheet": Table(
        "Salary sheet", "Net pay = basic + allowances - deductions. Type the deductions; this sheet does not decide them.",
        (4.6, 3, 3, 3, 3, 3, 3.4),
        (_head("Employee", "Basic", "HRA", "Other allowance", "PF", "Other deduction", "Net pay"),
         *(_row(f"[Name {n - 3}]", 0, 0, 0, 0, 0, f"=SUM(B{n}:D{n})-SUM(E{n}:F{n})") for n in range(4, 14)),
         _total("Total", *(f"=SUM({c}4:{c}13)" for c in "BCDEFG")))),
    "expense-tracker": Table(
        "Expense tracker", "Type each expense once. The summary on the right adds up each category.",
        (2.8, 5, 3.2, 3, 0.8, 3.4, 3),
        (_head("Date", "Description", "Category", "Amount", "", "Category", "Total"),
         *(_row("", "", kind, 0, "", kind, f"=SUMIF(C4:C20;F{n};D4:D20)")
           for n, kind in enumerate(("Travel", "Food", "Office", "Rent", "Other"), 4)),
         *(_row("", "", "", 0) for _ in range(9, 21)),
         _total("Total", "", "", "=SUM(D4:D20)", "", "", "=SUM(G4:G8)"))),
    "monthly-budget": Table(
        "Monthly budget", "Difference = planned - actual. A negative number means that you spent more than planned.",
        (5, 3.2, 3.2, 3.2),
        (_head("Income", "Planned", "Actual", "Difference"),
         *(_row(name, 0, 0, f"=B{n}-C{n}") for n, name in enumerate(("Salary", "Other income"), 4)),
         _total("Total income", "=SUM(B4:B5)", "=SUM(C4:C5)", "=B6-C6"),
         _head("Expenses", "Planned", "Actual", "Difference"),
         *(_row(name, 0, 0, f"=B{n}-C{n}") for n, name in enumerate(
             ("Rent", "Food", "Travel", "Electricity and phone", "Education", "Health", "Other"), 8)),
         _total("Total expenses", "=SUM(B8:B14)", "=SUM(C8:C14)", "=B15-C15"),
         _total("Left over", "=B6-B15", "=C6-C15", "=B16-C16"))),
    "stock-management": Table(
        "Stock management", "Closing = opening + received - issued. The last column warns at or below the reorder level.",
        (2.4, 4.8, 2.6, 2.6, 2.6, 2.6, 2.6, 3),
        (_head("Code", "Item", "Opening", "Received", "Issued", "Closing", "Reorder at", "Note"),
         *(_row(f"{n - 3:03d}", f"[Item {n - 3}]", 0, 0, 0, f"=C{n}+D{n}-E{n}", 0,
                f'=IF(AND(G{n}>0;F{n}<=G{n});"Order now";"")') for n in range(4, 16)),
         _total("Total", "", *(f"=SUM({c}4:{c}15)" for c in "CDEF"), "", "")), True),
    "sales-register": _register("Sales register", "Customer"),
    "purchase-register": _register("Purchase register", "Supplier"),
    "invoice-register": _register("Invoice register", "Customer"),
    "student-marksheet": Table(
        "Student marksheet", "Assumption: every subject is out of 100 and the pass mark is 33 in each subject.",
        (4.6, 2.3, 2.3, 2.3, 2.3, 2.3, 2.4, 2.4, 2.4),
        (_head("Student", "Hindi", "English", "Maths", "Science", "Social", "Total", "Percent", "Result"),
         *(_row(f"[Name {n - 3}]", 0, 0, 0, 0, 0, f"=SUM(B{n}:F{n})", f"=G{n}/5",
                f'=IF(G{n}=0;"";IF(MIN(B{n}:F{n})>=33;"Pass";"Fail"))') for n in range(4, 16)),
         _total("Average", *(f"=AVERAGE({c}4:{c}15)" for c in "BCDEFGH"), "")), True),
    "emi-calculator": Table(
        "EMI calculator", "Assumptions: a fixed rate, equal monthly instalments paid at the end of each month, no fees.",
        (6.4, 4),
        (_head("Loan", "Value"), ("input", ("Loan amount", 100000)), ("input", ("Interest per year (%)", 10)),
         ("input", ("Number of months", 12)), _head("Result", "Value"),
         _total("Monthly instalment (EMI)", "=IF(B5=0;B4/B6;PMT(B5/1200;B6;-B4))"),
         _total("Total payment", "=B8*B6"), _total("Total interest", "=B9-B4"))),
    "profit-and-loss": Table(
        "Profit and loss statement", "Type the amounts for one period. Tax is typed by you and not calculated.",
        (7, 4),
        (_head("Income", "Amount"), _row("Sales", 0), _row("Other income", 0), _total("Total income", "=SUM(B4:B5)"),
         _head("Expenses", "Amount"),
         *(_row(name, 0) for name in ("Cost of goods sold", "Salaries", "Rent", "Electricity", "Depreciation", "Other expenses")),
         _total("Total expenses", "=SUM(B8:B13)"), _total("Profit before tax", "=B6-B14"), _row("Tax", 0),
         _total("Net profit", "=B15-B16"))),
    "gst-calculator": Table(
        "GST calculator", "Assumptions: the rate in column D is typed by you, and a sale inside one state splits it into equal halves.",
        (5, 2.6, 3, 2.4, 3, 2.8, 2.8, 3.2),
        (_head("Item", "Quantity", "Price", "GST %", "Taxable value", "CGST", "SGST", "Total"),
         *(_row(f"[Item {n - 3}]", 0, 0, 18, f"=B{n}*C{n}", f"=ROUND(E{n}*D{n}/200;2)", f"=ROUND(E{n}*D{n}/200;2)",
                f"=SUM(E{n}:G{n})") for n in range(4, 12)),
         _total("Total", "", "", "", *(f"=SUM({c}4:{c}11)" for c in "EFGH")))),
    "income-tax-calculator": Table(
        "Income tax estimate",
        "Assumptions: new regime, resident individual, financial year 2025-26, salary only. No surcharge or marginal relief.",
        (7.4, 4, 3, 4),
        (_head("Your income", "Amount"), ("input", ("Gross salary for the year", 0)), ("input", ("Standard deduction", 75000)),
         _total("Taxable income", "=MAX(0;B4-B5)"),
         _head("Income above", "Up to", "Rate %", "Tax"),
         *(("slab", (low, high, rate, f"=MAX(0;MIN(B6;B{n})-A{n})*C{n}/100")) for n, (low, high, rate) in enumerate(
             ((0, 400000, 0), (400000, 800000, 5), (800000, 1200000, 10), (1200000, 1600000, 15), (1600000, 2000000, 20),
              (2000000, 2400000, 25), (2400000, 9999999999, 30)), 8)),
         _head("Result", "Amount"), ("input", ("No tax up to a taxable income of", 1200000)), ("input", ("Cess (%)", 4)),
         _total("Tax before cess", "=IF(B6<=B16;0;SUM(D8:D14))"), _total("Estimated tax with cess", "=ROUND(B18*(1+B17/100);0)"),
         _row("Check the slabs, rates and limits for your year before you use this estimate."))),
}

_NS = "".join(f' xmlns:{short}="urn:oasis:names:tc:opendocument:xmlns:{long}"' for short, long in (
    ("office", "office:1.0"), ("draw", "drawing:1.0"), ("svg", "svg-compatible:1.0"), ("table", "table:1.0"),
    ("text", "text:1.0"), ("style", "style:1.0"), ("of", "of:1.2"), ("fo", "xsl-fo-compatible:1.0"),
    ("number", "datastyle:1.0")))


def _reference(formula: str) -> str:
    """"SUM(B2:B5)" as the file format writes it: "SUM([.B2:.B5])"."""
    return re.sub(r"\b([A-Z]{1,2}\d+)(?::([A-Z]{1,2}\d+))?\b",
                  lambda match: f"[.{match[1]}:.{match[2]}]" if match[2] else f"[.{match[1]}]", formula)


def _ods(sheet: Table) -> str:
    def look(name: str, cell: str, text: str = "", data: str = "") -> str:
        return (f'<style:style style:name="{name}" style:family="table-cell"{f" style:data-style-name=\'{data}\'" if data else ""}>'
                f"<style:table-cell-properties {cell}/><style:text-properties {text}/></style:style>")

    border = 'fo:border="0.5pt solid #c3cad6" fo:padding="0.08cm"'
    styles = (
        '<number:number-style style:name="N"><number:number number:decimal-places="2" number:min-integer-digits="1" '
        'number:grouping="true"/></number:number-style>'
        '<number:number-style style:name="G"><number:number number:decimal-places="0" number:min-integer-digits="1" '
        'number:grouping="true"/></number:number-style>'
        + look("title", 'fo:background-color="transparent"', f'fo:font-size="17pt" fo:font-weight="bold" fo:color="#{GREEN}"')
        + look("note", 'fo:background-color="transparent"', f'fo:font-size="9pt" fo:font-style="italic" fo:color="#{GREY}"')
        + look("head", f'fo:background-color="#{GREEN}" {border}', 'fo:color="#ffffff" fo:font-weight="bold"')
        + look("cell", border) + look("money", border, "", "N") + look("whole", border, "", "G")
        + look("input", f'fo:background-color="#fff6d6" {border}', "", "G")
        + look("total", f'fo:background-color="#e6f1ea" {border}', 'fo:font-weight="bold"')
        + look("totalmoney", f'fo:background-color="#e6f1ea" {border}', 'fo:font-weight="bold"', "N")
        + look("totalwhole", f'fo:background-color="#e6f1ea" {border}', 'fo:font-weight="bold"', "G")
        + "".join(f'<style:style style:name="w{n}" style:family="table-column"><style:table-column-properties '
                  f'style:column-width="{width}cm"/></style:style>' for n, width in enumerate(sheet.widths)))

    def cell(kind: str, value: Any) -> str:
        if isinstance(value, str) and value.startswith("="):
            name = ("total" if kind == "total" else "") + ("whole" if sheet.whole else "money")
            return (f'<table:table-cell table:style-name="{name}" '
                    f'table:formula="{escape("of:=" + _reference(value[1:]), {chr(34): "&quot;"})}" office:value-type="float"/>')
        if isinstance(value, int | float):
            name = {"input": "input", "slab": "whole"}.get(kind, "whole" if value or sheet.whole else "money")
            return f'<table:table-cell table:style-name="{name}" office:value-type="float" office:value="{value}"/>'
        name = {"head": "head", "total": "total"}.get(kind, "cell")
        return (f'<table:table-cell table:style-name="{name}" office:value-type="string"><text:p>{escape(value)}</text:p>'
                "</table:table-cell>")

    rows = "".join(f'<table:table-row><table:table-cell table:style-name="{name}" office:value-type="string"><text:p>'
                   f"{escape(text)}</text:p></table:table-cell></table:table-row>"
                   for name, text in (("title", sheet.title), ("note", sheet.note)))
    rows += "".join("<table:table-row>" + "".join(cell(kind, value) for value in cells) + "</table:table-row>"
                    for kind, cells in sheet.rows)
    columns = "".join(f'<table:table-column table:style-name="w{n}"/>' for n in range(len(sheet.widths)))
    return (f'<office:document-content{_NS} office:version="1.3"><office:automatic-styles>{styles}</office:automatic-styles>'
            f'<office:body><office:spreadsheet><table:table table:name="Sheet1">{columns}{rows}</table:table>'
            "</office:spreadsheet></office:body></office:document-content>")


# ---- Slides ----------------------------------------------------------------------------------------------------------

# A slide is a title and its lines. The first and the last slide are drawn as covers; "|" makes two columns.
SLIDES: dict[str, tuple[str, list[tuple[str, list[str]]]]] = {
    "business-presentation": (BLUE, [
        ("[Business proposal]", ["[Company name]", "[Presenter and date]"]),
        ("The opportunity", ["[Who the customer is]", "[What the customer needs today]", "[How large the market is, with its source]"]),
        ("Our solution", ["[What you offer]", "[Why it is different]", "[Proof: a customer, a trial or a result]"]),
        ("Plan and cost", ["Plan|[First step and date]|[Second step and date]", "Cost|[Item and amount]|[Total]"]),
        ("[Decision we need today]", ["[Owner and next step]", "[Contact]"])]),
    "educational-presentation": ("1E7145", [
        ("[Title of the lesson]", ["[Subject and class]", "[Teacher]"]),
        ("What we will learn", ["[First objective]", "[Second objective]", "[Third objective]"]),
        ("Key idea", ["[Explain the idea in one sentence]", "[Give an example from daily life]", "[Add a picture from Insert, Insert image]"]),
        ("Activity", ["Steps|[Step 1]|[Step 2]", "Materials|[Material]|[Material]"]),
        ("Review", ["[Question 1]", "[Question 2]"])]),
    "project-report": ("6A52A3", [
        ("[Project name]", ["[Reporting period]", "[Team]"]),
        ("Progress", ["[Milestone completed, with date]", "[Milestone completed, with date]", "[Milestone in progress]"]),
        ("Budget and time", ["Budget|[Planned amount]|[Spent amount]", "Time|[Planned finish]|[Expected finish]"]),
        ("Risks", ["[Risk, its effect and what you are doing about it]", "[Risk, its effect and what you are doing about it]"]),
        ("Next steps", ["[Action, owner and date]", "[Action, owner and date]"])]),
    "company-introduction": ("0F6F80", [
        ("[Company name]", ["[What you do, in one line]", "[City and year of founding]"]),
        ("Who we are", ["[Your story in two lines]", "[Number of people and offices]", "[What you stand for]"]),
        ("What we offer", ["Products|[Product]|[Product]", "Services|[Service]|[Service]"]),
        ("Our customers", ["[Customer or sector]", "[Customer or sector]", "[A result you may share]"]),
        ("Contact us", ["[Phone and email]", "[Address]"])]),
    "sales-presentation": (RUST, [
        ("[Proposal for customer name]", ["[Your company]", "[Presenter and date]"]),
        ("What you told us", ["[The customer's goal]", "[The customer's problem]", "[The customer's deadline]"]),
        ("What we propose", ["[Product or service]", "[How it solves the problem]", "[What is included]"]),
        ("Price and timing", ["Price|[Item and amount]|[Total and taxes]", "Timing|[Start]|[Delivery]"]),
        ("Next step", ["[What the customer needs to approve]", "[Contact]"])]),
    "training-presentation": ("2F5D50", [
        ("[Training title]", ["[Trainer]", "[Date and place]"]),
        ("After this session you can", ["[Skill]", "[Skill]", "[Skill]"]),
        ("Demonstration", ["[Step 1]", "[Step 2]", "[Step 3]"]),
        ("Practice", ["Exercise|[Task]|[Time allowed]", "Check|[How to see that it is right]|[Common mistake]"]),
        ("Questions and resources", ["[Where to read more]", "[Who to ask]"])]),
}


def _odp(colour: str, slides: list[tuple[str, list[str]]]) -> str:
    def text(name: str, size: int, tint: str, bold: bool = False) -> str:
        return (f'<style:style style:name="{name}" style:family="paragraph"><style:paragraph-properties fo:margin-bottom="0.35cm"/>'
                f'<style:text-properties fo:font-size="{size}pt" fo:color="#{tint}" '
                f'fo:font-weight="{"bold" if bold else "normal"}" fo:font-family="Liberation Sans"/></style:style>')

    def shape(name: str, fill: str) -> str:
        return (f'<style:style style:name="{name}" style:family="graphic"><style:graphic-properties draw:stroke="none" '
                f'draw:fill="{"solid" if fill else "none"}"{f" draw:fill-color=\'#{fill}\'" if fill else ""}/></style:style>')

    styles = (shape("Box", "") + shape("Colour", colour) + shape("Pale", "EEF1F6")
              + text("Cover", 38, "FFFFFF", True) + text("CoverLine", 20, "FFFFFF")
              + text("Title", 28, colour, True) + text("Body", 20, "243450") + text("Head", 20, colour, True))

    def bar(style: str, x: float, y: float, wide: float, high: float) -> str:
        return (f'<draw:rect draw:style-name="{style}" svg:x="{x}cm" svg:y="{y}cm" svg:width="{wide}cm" '
                f'svg:height="{high}cm"/>')

    def words(items: list[tuple[str, str]], x: float, y: float, wide: float, high: float) -> str:
        inside = "".join(f'<text:p text:style-name="{style}">{escape(value)}</text:p>' for style, value in items)
        return (f'<draw:frame draw:style-name="Box" svg:x="{x}cm" svg:y="{y}cm" svg:width="{wide}cm" svg:height="{high}cm">'
                f"<draw:text-box>{inside}</draw:text-box></draw:frame>")

    pages = ""
    for number, (title, lines) in enumerate(slides):
        if number in (0, len(slides) - 1):
            body = (bar("Colour", 0, 0, 28, 15.75) + words([("Cover", title)], 2, 4.2, 24, 3.4)
                    + words([("CoverLine", item) for item in lines], 2, 8.6, 24, 4))
        else:
            body = bar("Colour", 0, 0, 0.7, 15.75) + words([("Title", title)], 1.8, 0.9, 24, 2)
            if "|" in lines[0]:
                for side, item in enumerate(lines):
                    head, *rest = item.split("|")
                    x = 1.9 + side * 12.4
                    body += bar("Pale", x, 3.6, 11.8, 9.6)
                    body += words([("Head", head), *(("Body", value) for value in rest)], x + 0.5, 4, 10.8, 8.4)
            else:
                body += words([("Body", "\u2022 " + item) for item in lines], 1.8, 3.8, 24, 9.6)
        pages += f'<draw:page draw:name="Slide {number + 1}">{body}</draw:page>'
    return (f'<office:document-content{_NS} office:version="1.3"><office:automatic-styles>{styles}</office:automatic-styles>'
            f"<office:body><office:presentation>{pages}</office:presentation></office:body></office:document-content>")


IDS = {"writer": tuple(WRITER), "sheets": tuple(SHEETS), "slides": tuple(SLIDES)}


def write(folder: Path, kind: str, name: str) -> None:
    """Puts the template into the editor's private folder, where the engine opens it."""
    if name not in IDS.get(kind, ()):
        raise ValueError("unknown template")
    if kind == "writer":
        _docx(WRITER[name], folder / "input.docx")
        return
    suffix, form = ("ods", "spreadsheet") if kind == "sheets" else ("odp", "presentation")
    content = _ods(SHEETS[name]) if kind == "sheets" else _odp(*SLIDES[name])
    mime = "application/vnd.oasis.opendocument." + form
    with zipfile.ZipFile(folder / f"input.{suffix}", "x") as archive:
        archive.writestr("mimetype", mime)
        archive.writestr("content.xml", content)
        archive.writestr("META-INF/manifest.xml", (
            '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
            f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/>'
            '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>'))
