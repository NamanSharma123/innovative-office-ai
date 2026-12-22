# Scope addendum 002: one integrated suite, documents open inside the application
Version 1.0, 2026-12-22. Authorised by the product owner (Innovative AI Solutions) in the final product-completion directive (section 24) of 2026-12-22. **This addendum adds acceptance requirements. It does not edit or weaken `docs/specs/PRODUCT-CONTRACT.md`, v2/v3, or ADDENDUM-001. Where it and a security requirement differ, the security requirement wins.**

## 1. Requirement
Every supported document must open, render, edit, save and reopen **inside the Innovative Office AI window**, on Windows, macOS and Linux. LibreOffice is an internal engine, never a user-facing office application.

| Area | Formats |
|---|---|
| Writer | DOCX, DOC, ODT, RTF, TXT and others the contract approves |
| Sheets | XLSX, XLS, ODS, CSV, TSV |
| Slides | PPTX, PPT, ODP |
| PDF Studio | PDF preview, navigation, supported manipulation, export; scanned PDF viewing and OCR |

Each format is subject to the validation in ADR 0003 **before** any engine process sees it. Unsupported or unsafe files get a clear explanation; nothing is handed to another program.

## 2. Strict rules
1. No separate LibreOffice window or splash for document editing; no Word/Excel/PowerPoint; no external browser as a substitute; the engine and workers stay invisible. Native file pickers, print dialogs and legitimate system permission dialogs are allowed.
2. Entry points: Home Open, File menu, Ctrl+O (Cmd+O on macOS), Recent, drag and drop, native picker, Open With, double-click when the product is the user's chosen default, templates, recovery, Secure Locker (authorised workflow, no needless plaintext), OCR and translator output.
3. The type is detected from the **validated** document and routed to the right editor; the user does not pick it first.
4. File associations only with the user's consent; the product never replaces an existing default silently.
5. Several documents (any mix, including several of one type) in one window, each with its own tab, undo history, dirty state, recovery state and saving. Switching never closes, saves or asks Save As. Admission follows measured memory; nothing is closed or discarded under memory pressure.
6. Module integration without manual export/import: OCR and translation results open in an editor, Formula Builder inserts validated formulas into the active Sheets document, PDF exports preview in PDF Studio, templates create documents in the editor, recovery reopens in the matching editor.
7. Loading is non-blocking, with progress and cancellation; no isolation is given up for speed.

## 3. Acceptance (installed application, real windows, synthetic files, screenshots, repeated runs; no mock as final evidence)
1. Start from the Desktop shortcut. 2. Open an existing DOCX, edit, save in Writer. 3. Open an XLSX without closing Writer; edit cells and formulas. 4. Open a PPTX without closing the others; edit. 5. Open a PDF in PDF Studio. 6. Switch among all four tabs; unsaved changes intact. 7. Save the editable ones, close, reopen; formatting, formulas and content intact. 8. File associations and Open With. 9. No browser, no separate LibreOffice window. 10. No development tools and no administrator rights for ordinary use. 11. Clean shutdown and resource release.

## 4. The product is not complete if
existing supported documents cannot be opened securely; documents open outside the application; a separate LibreOffice window appears; switching documents forces saving or closing; supported documents cannot be edited, saved and reopened; the interface freezes during normal document work; core document work needs development tools; or mandatory security requirements are unverified.

## 5. Status (2026-12-22)
Documents **created** in the product open, edit, save and switch inside the window on Windows (multi-document tabs verified in the installed window, `docs/FEATURE-VERIFICATION-MATRIX.md`). Opening **existing** files is implemented for DOCX, XLSX and PPTX behind the closed ADR 0003 gate and is not enabled. Everything else in section 1 and 2 is NOT implemented or NOT verified; the matrix carries the per-item status. This addendum does not enable anything and does not count as evidence.
