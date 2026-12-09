"""An assistant answer as a Word document: headings, lists and code kept, everything else plain text."""

import re
from pathlib import Path

from engine.text_documents import clean

_HEADING = re.compile(r"(#{1,4})\s+(.*)")
_BULLET = re.compile(r"\s*[-*•]\s+(.*)")
_NUMBERED = re.compile(r"\s*\d{1,3}[.)]\s+(.*)")
_EMPHASIS = re.compile(r"(\*\*|__)(.+?)\1")


def write_docx(text: str, target: Path) -> None:
    """No field, link, macro or formula is ever created: only paragraphs of text."""
    from docx import Document

    document = Document()
    code = False
    for line in clean(text).split("\n"):
        if line.strip().startswith("```"):
            code = not code
        elif code:
            document.add_paragraph(line, style="No Spacing")
        elif found := _HEADING.fullmatch(line):
            document.add_heading(_EMPHASIS.sub(r"\2", found.group(2)), level=len(found.group(1)))
        elif found := _BULLET.fullmatch(line):
            document.add_paragraph(_EMPHASIS.sub(r"\2", found.group(1)), style="List Bullet")
        elif found := _NUMBERED.fullmatch(line):
            document.add_paragraph(_EMPHASIS.sub(r"\2", found.group(1)), style="List Number")
        elif line.strip():
            document.add_paragraph(_EMPHASIS.sub(r"\2", line))
    with target.open("wb") as handle:
        document.save(handle)
