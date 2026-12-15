# ADR 0009: documents are edited inside the application window

Status: accepted by the owner on 2026-12-15 (contract wording amended, see below). Implementation is gated by a spike.

## Context
Today a new document is saved to disk first (a save dialog, then a job that makes a blank file with a hidden engine), and only
then opened in a separate LibreOffice window (`soffice.bin`). Measured on 2026-12-15 on the development computer: that window
appears about 3 s after launch (8.5 s the first time), on top of the save dialog and the create job. The owner wants
documents to open instantly inside the application, like one program, fully offline, with a licence that allows a closed-source
product, and files that open correctly in Microsoft Office.

## Options considered
A. A JavaScript office editor in the React app (for example Univer). Fast to open. Office-file fidelity is weak for DOCX and
PPTX, and Univer's import/export of Office files is a paid "Pro" feature with its own licence (to be confirmed with the
vendor). OnlyOffice is AGPL-3.0 and needs a paid licence for closed-source use. Contract: no editor from scratch.
B. LibreOffice as the engine, drawn into the app (LibreOfficeKit tiled rendering). Full fidelity, no LibreOffice window ever,
cross-platform. Very large effort (toolbar and every dialog rebuilt in React). The LibreOfficeKit entry points exist in this
Windows build (`libreofficekit_hook`, `lok_preinit`); that it works here is not demonstrated.
C. The real, restricted LibreOffice editor hosted inside the application window (window re-parenting), with a pre-started
engine and a document that exists before it is saved. Full fidelity, no new components, reuses the whole security design.
Windows only. LibreOffice's own small dialogs (Save As, Insert Table, Sort) still appear as pop-ups.

## Decision
Take C first, behind a spike. B stays the long-term route if "no LibreOffice window at all" or Linux/macOS becomes a
requirement: sessions, working copies and the restricted launch are the same in both. A is not taken for DOCX/PPTX.

## Spike (must pass before any product code)
1. The restricted editor's window can be placed inside a host window and sized with it.
2. Keyboard input, including Hindi, reaches the document; focus moves between the application and the editor.
3. Correct at 100%, 125% and 150% scaling.
4. A new, untitled document appears in under 1 s from a ready engine (a measurement, not a target met).
5. The restricted token, job limits, working-folder ACLs and network protection are unchanged.
If any of these fails, this ADR is revisited with the evidence before more is built.

## Unchanged
Offline operation; macros off; network protection verified before any editor starts; `OPENING_USER_FILES_ENABLED` and
`ISOLATION_BOUNDARY_VERIFIED` stay False until their acceptance passes; the WebView2 policy; working copies; no new
dependency without a licence check (none is expected for C).

## Consequences
Windows only for the first version. The "no separate LibreOffice window, ever" wish is met for documents but not for
LibreOffice's modal dialogs. Contract amended in `PRODUCT-CONTRACT.md` (mission paragraph); the previous wording is quoted
there.
