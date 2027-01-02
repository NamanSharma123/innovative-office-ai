# LibreOfficeKit feasibility spike (ADR 0010 D2): plan, gates, first data point

Owner approval 2026-12-18: a **time-boxed feasibility investigation**, not a production migration. The Windows embedded editor
(Win32 reparenting, ADR 0009) stays the production editor and is not touched. Branch: `feature/editor-host-lok`.
Time box: 10 working days from the start of the first native macOS run. Stop and report earlier if a gate is clearly failed.

## What is being tested
LibreOfficeKit (LOK) lets an application load a document inside LibreOffice, ask it to paint rectangles ("tiles") of a page
into pixel buffers, and send keyboard, mouse and clipboard events to it. The application window would draw the tiles itself
(canvas in the existing React view), so no foreign window is embedded and the same approach works on macOS, Linux and Windows.

## First data point (Windows, measured 2026-12-18, read-only)
The product's stock engine (LibreOffice 26.8.3.1, `program\\mergedlo.dll`) **exports** `libreofficekit_hook`,
`libreofficekit_hook_2`, `lok_preinit` and `lok_preinit_2`, and contains `doc_paintTile` strings; `swlo.dll`, `sclo.dll` and
`sdlo.dll` carry LOK code (Writer, Calc, Impress). So the stock Windows build already has the LOK entry points; the
client-side `lok_init` wrapper is a header in the LibreOffice source, not a library. Not yet shown: an actual tile
painted, input handled, or a file saved through LOK. Evidence: spike script output in `docs/spikes/` once written.
On macOS and Linux the stock distributions (LibreOffice.app, distro packages) must be checked the same way, then with the
product's own engine pack per platform (the engine pack is per platform anyway).

## Gates (every one must pass on native macOS ARM64; Linux and Windows are recorded separately)
| # | Gate | Pass rule |
|---|---|---|
| G1 | Load | `libreofficekit_hook_2` returns a handle; a synthetic DOCX, XLSX and PPTX load with macros disabled and links not updated |
| G2 | Render | a page tile of each type is painted to a bitmap and shown in the application window (not a browser tab) |
| G3 | Input | English typing, Hindi typing (system IME composition, conjuncts), Backspace, selection by mouse and keyboard, copy/paste inside the document |
| G4 | Save | DOCX saved through the product's own atomic Save path, reopened by LibreOffice and by python-docx with the typed English and Hindi text intact |
| G5 | Spreadsheet and slides | enter a formula `=SUM(A1:A3)`, see the result; add a slide, type a title; tiles update |
| G6 | Security | the LOK process runs under the same fixed command allowlist and working-folder rules as the editor agent (B22); no arbitrary UNO or URL; macros off; no network (platform isolation still to be built) |
| G7 | Resources | startup to first tile, resident memory with one document, idle after close; target: no worse than the Windows editor's measured numbers on an 8 GB machine |
| G8 | Licence | redistribution terms of LibreOffice (MPL-2.0 and parts under other licences), the LOK headers, trademark rules for the name "LibreOffice" in product text, per-platform bundle notices: written assessment, no legal conclusion without counsel |

## Work split (shared interface: `engine/embed/host.py` and a new `engine/embed/lok.py`; no edits to `windows.py`)
- macOS collaborator: G1 to G5 and G7 on Apple Silicon first, then Intel; macOS packaging notes for the engine pack.
- Linux collaborator: G1, G2, G7 feasibility (Wayland and X11), then G3 to G5.
- Windows developer: G1 and G2 on the product engine, G6 design (command allowlist reuse), G8.
- Security reviewer: G6 and isolation design per platform.

## Decision after the spike
Report with measured numbers and failed gates. Options then: adopt LOK for macOS and Linux (keep Windows reparenting until parity),
adopt everywhere, or choose another path from ADR 0010 D2. The owner decides. No production dependency is added before that.

## Risks known now
Fidelity gaps (toolbars, dialogs, sidebar are not rendered by tiles: the product must provide its own UI for them, which is
the Writer/Sheets/Slides toolbars it already has); Hindi IME composition through synthetic key events is unproven; LOK is
less documented than UNO; editing performance over a bitmap pipeline; maintaining our own selection and cursor overlay.
