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

## Spike findings, part 1 (2026-12-15, scratch scripts only, a tkinter host window, synthetic documents)
| Item | Result |
|---|---|
| Restricted editor window placed inside a host window (`SetParent`, caption removed) | PASS: no error, Writer appears inside the host with its "Macros disabled" banner |
| Keyboard input reaches the document, including Hindi text sent as Unicode; Ctrl+S saves | PASS: both paragraphs found in the saved DOCX. NOT RUN: a real Hindi keyboard layout or IME |
| Resize follows the host | PASS (900x600 host gave a 900x600 editor) |
| Scaling | PASS at 125% only (host and editor both report 120 dpi). 100% and 150% NOT RUN |
| New blank document from an already running editor | PARTIAL: the first request opened in 0.46 s (Writer) and 0.48 s (Calc). Later command-line requests did not open anything, so a reliable warm start needs a controlled channel (a random-name UNO pipe with its own access rule), not command-line forwarding. NOT RUN |
| Cold start of the editor, for comparison | 3.0 s typical, 7.6 to 8.5 s the first time |
| Restricted token, job limits, folder access | unchanged: the same launcher was used |

Open points the next part of the spike must settle before product code:
- **Overlay limit.** The application page is a WebView2 control. A native editor window cannot be drawn inside web content; it
  can only be placed over a rectangle of the page. HTML that should appear above it (menus, the command palette, toasts, dialogs)
  would be hidden behind the editor, so the editor must be hidden or shrunk while such HTML is shown. Needs a test in the real
  pywebview host, not tkinter.
- **Warm start channel and its security.** The editor answered a request from an unrestricted process through its start-up
  pipe, so any process of the same user could ask it to open something. A product design must restrict who can talk to it.
- 100% and 150% scaling, multiple monitors, focus moving between the page and the editor, a real Hindi keyboard.
