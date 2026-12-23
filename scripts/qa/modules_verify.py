"""Reads what scripts/qa/installed_modules_check.ps1 produced, with libraries other than the ones that wrote it.
Usage: python modules_verify.py <work folder>. Prints PASS/FAIL lines; exit 1 on any FAIL."""

import difflib
import hashlib
import sys
from pathlib import Path

import pypdf
import pypdfium2
from docx import Document

HINDI = "यह हिन्दी पाठ निकालने की जाँच है।"
failures = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures
    failures += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, detail)


def words(path: Path) -> str:
    return " ".join(paragraph.text for paragraph in Document(str(path)).paragraphs)


def main(work: Path) -> None:
    out = work / "out"
    one = (out / "one.txt").read_text(encoding="utf-8-sig")
    check("pdf_text_has_every_page", all(f"Invoice page {n} synthetic" in one for n in (1, 2, 3)))
    merged = out / "merged.pdf"
    reader = pypdf.PdfReader(merged)
    widths = [int(page.mediabox.width) for page in reader.pages]
    check("merged_pdf_has_five_pages_in_order", widths == [401, 402, 403, 401, 402])
    document = pypdfium2.PdfDocument(str(merged))
    texts = [document[i].get_textpage().get_text_range() for i in range(len(document))]
    both = "Invoice page 1" in texts[0] and "Ledger page 2" in texts[4]
    check("merged_pdf_text_from_both_files", both, texts[4].strip())
    scan = (out / "scan.txt").read_text(encoding="utf-8-sig")
    check("ocr_english_text", "Installed check 4821" in scan, scan.strip())
    recognised = words(out / "hindi.docx")
    ratio = difflib.SequenceMatcher(None, "".join(recognised.split()), "".join(HINDI.split())).ratio()
    check("ocr_hindi_text_recognised", ratio >= 0.6, f"similarity {ratio:.2f}: {recognised.strip()}")
    pages = (out / "pages.txt").read_text(encoding="utf-8-sig")
    check("ocr_chosen_pages_only_in_order", "charlie" in pages and "alpha" in pages and "bravo" not in pages
          and pages.index("charlie") < pages.index("alpha"))
    for name in ("vault-sample.docx", "vault-big.txt"):
        same = hashlib.sha256((out / name).read_bytes()).digest() == hashlib.sha256((work / name).read_bytes()).digest()
        check(f"locker_export_matches_original_{name}", same)
    stored = [path for path in (work / "data" / "locker-vault").rglob("*") if path.is_file()]
    secret = b"Synthetic locker content 7319"
    hidden = all(secret not in p.read_bytes() and b"vault-" not in p.read_bytes() and "vault-" not in p.name
                 for p in stored)
    check("locker_storage_holds_no_readable_content_or_names", hidden, f"{len(stored)} files")
    translated = out / "translation.docx"
    if translated.exists():
        check("translation_saved_as_word", bool(words(translated).strip()), words(translated).strip())
    else:
        print("NOT RUN translation_saved_as_word: no translation add-on")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    main(Path(sys.argv[1]))
    sys.exit(1 if failures else 0)
