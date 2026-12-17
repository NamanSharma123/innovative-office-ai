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

## Spike findings, part 2 (2026-12-15, scratch scripts only, the real pywebview + WebView2 host, synthetic documents)
| Item | Result |
|---|---|
| Editor inside the real pywebview/WebView2 window | PASS. The page is not given any native function: Python reads the editor's rectangle with `evaluate_js` (page to Python only), and places the editor there. Resizing the host moved it with the page (1278x879 to 928x729 px at 125%) |
| HTML above the editor (menus, palette, toasts) | CONFIRMED LIMIT: HTML is drawn behind the native editor window. Hiding the editor while the HTML is shown reveals it (PASS). A still picture of the editor shown in the page instead of a blank gap: NOT RUN |
| Keyboard focus between the page and the editor with real mouse clicks | PASS only after the host's UI thread and the editor's thread share an input queue (`AttachThreadInput`): page input, then document (English and Hindi text, saved), then page input again were all correct. Without it, clicking the editor left the keys in the page. A polling workaround I tried did not work |
| A hung editor | RISK, measured: with the editor process frozen, the page still answered and took typing, but a window resize blocked for about 520 s and Windows showed the host as not responding. A frozen LibreOffice can freeze the application window. Not yet measured without the shared input queue, so the cause (queue or re-parenting) is not separated. Needs a watchdog (detect a hung editor, hide it, end only our own editor, restore from the 1-minute recovery copy): NOT RUN |
| Warm start through a UNO pipe on the restricted editor (random 192-bit name) | PASS. The application's client connected in 0.01 s; new Writer, Calc and Impress documents opened in 0.20 to 0.28 s each, five in a row, all inside the restricted editor. An unrestricted editor gave 0.23 to 0.63 s. The earlier failure was my own test probe taking the pipe's only instance. The earlier command-line forwarding (one request only) is not a basis for the design |
| Pipe security | RECORD IN THE THREAT MODEL: the pipe name is secret only against programs that cannot list `\\.\pipe\`; any process of the same user can list it, connect, and drive the editor through UNO, which macro security does not cover. This is the same-user assumption already accepted for the headless engine. A mitigation to design: one pipe per launch, closed when the editor closes, nothing else exposed |
| Token, job, folder access, network protection | unchanged (same launcher; only the extra `--accept` argument was added in the scratch test) |

Still NOT RUN: 100% and 150% scaling (needs a Windows display setting change, not done), several monitors, a real Hindi keyboard layout or IME (only Unicode key input was sent), Sheets and Slides re-parented in the host (only Writer was; the same mechanism), and where an untitled document goes at first Save.

## Gate status after the spike
1 placed and sized in a host window: PASS. 2 keyboard and focus: PARTIAL (works with a shared input queue; real IME NOT RUN).
3 scaling: PARTIAL (125% only). 4 under 1 s from a ready engine: PASS (0.2 to 0.3 s). 5 security unchanged: PASS, plus three new risks
above (overlay, hung editor, pipe). The evidence supports option C, with these conditions for the product design: the page never
receives a native function; the editor is hidden or replaced by a picture while page overlays are open; a watchdog protects the
window from a hung editor; one short-lived pipe per editor launch.

## Owner approval of option C (2026-12-15)
The owner approved option C for production, subject to the security, responsiveness, compatibility and licensing rules of the
approval directive. The product experience is: React is the shell (navigation, tabs, toolbars, AI); the restricted native
LibreOffice editor is the editing surface. This is **not** a browser-native editor and must not be described as one.
Documents are never edited in a separate standalone LibreOffice window. Product-owned dialogs are preferred for Save, Save As and
Export. A native modal dialog that cannot be avoided must belong to the application, must not look like a separate editor, and must be
listed and tested (none is accepted yet; see open items). The host interface (`engine/embed/host.py`) is platform neutral; only
`windows.py` is Windows code. Windows is first; Linux and macOS need their own host.

## Production implementation (2026-12-15), status separated from the spike
Experimental proof: the two spikes above. Production code: `apps/backend/engine/embed/` (host, Windows host, broker client,
session, manager, API views), `engine/editor_broker.py` (the allowlisted broker that runs under LibreOffice's Python), and
`apps/frontend/src/components/editor.tsx`. Design points that came from the spike evidence:
- One native worker thread does every call into the editor. Windows asks `SendMessageTimeoutW(WM_NULL, ABORTIFHUNG)` with a short
  bound; two seconds without an answer is UNRESPONSIVE, and nothing is posted to a window that does not answer.
- The editor window is **not** owned by or a child of the application window (that relation made `window.resize` of the
  application block until a frozen editor returned: 11 s in a bounded test, 520 s earlier). It is an independent borderless window,
  adopted by process id and window class, placed asynchronously directly above the application window.
- No flash: the editor starts with `--invisible`; the document is created hidden over UNO; the window is adopted and placed first,
  then revealed (`show`). The acceptance test asserts the window was never visible before the reveal.
- The page never receives a window handle or a native function. It sends a region (CSS pixels plus viewport width), an overlay
  flag, and a named command from a fixed table. Region, command and body keys are validated strictly, including nested objects.
- The broker accepts: new, show, state, store_as, store, export_pdf, dispatch (named table), close, shutdown. Names are plain names,
  never paths; files go only into the session working folder; error codes are fixed.
- Product-owned Save: the first Save uses the product save dialog and never overwrites an existing file; later saves compare the
  destination's sha256 and refuse (409) if someone else changed it; PDF export writes a new file only.
- Closing with unsaved changes returns 409 unless the page asks the person first. A document closed right after opening asks the
  editor once (2 s bound); an editor that does not answer counts as unsaved.

Measured on real LibreOffice, synthetic documents, this computer (not a target):
- application window resize while the real editor was frozen: 12 to 16 ms (TEST-EMB-10, run twice); UNRESPONSIVE reported, READY after resume.
- cold new Writer document, click to editable: 3.4 to 3.8 s. No warm spare exists yet, so the under-1-s target is **not met in the product**
  (the spike measured 0.2 to 0.3 s for the document step alone, from a warm engine).
- in-window acceptance on the real shell (`scripts/qa/embedded_editor_dev_mode.py`, report under the QA data folder): 21 of 21 PASS: opens
  inside the window; no file before Save; exactly one visible editor window; editor exactly over the editing area; title Untitled and the unsaved
  marker; keyboard reaches the editor; follows a resize; palette hides and returns the editor; Save keeps typed English and Hindi text and
  the table; title follows the saved name; second Save without a dialog; a file changed by someone else is never overwritten; PDF exported;
  the close confirmation hides the editor and Keep editing returns it; closing ends the editor and removes its folder; a second document can start;
  the window closes cleanly. The screenshot is a PrintWindow render of the application window only (a screen copy leaked unrelated desktop
  pixels once; that file was deleted and the capture helper replaced).

## Same-user UNO pipe: measured result and residual risk (needs explicit security acceptance)
Each editor launch uses a pipe name `ioai-<48 hex>` that is visible in the editor's command line to any same-user process. The unguessable name
is **not** treated as authentication. Measured: a same-user stranger that connects while the broker holds the connection gets no answer (the
bounded test hit its 20 s limit) and the broker is undisturbed (TEST-EMB-22); the broker's own command line does not carry the pipe name.
Residual risk, not eliminated: before the broker attaches (about 2.5 s at start) and after it ends, a same-user program that reads the command
line could attach and send UNO commands to the restricted editor. That program already runs as the same user, outside the restricted token, so
the editor adds no new capability to it, but it could read or alter the open working copy. The page and the network cannot reach the pipe.
**The owner must accept this explicitly before commercial release**; stronger options (a broker-owned socket with a handshake, or pipe ACLs) need
a separate design and are not built.

## Open items against the approval directive (not done)
Ctrl+S and File>Save As inside the editor window are not intercepted, so LibreOffice would show its own dialog; File>New and File>Open inside the
editor are not disabled; no warm spare editor (cold 3.4 to 3.8 s); Sheets and Slides have no dedicated toolbars and were not run in the host; images,
Save As in the product, reopening a saved document, recovery of unsaved untitled work, a close-application confirmation, tabs; 100% and 150% scaling,
several monitors and a real Hindi IME were not tested. Opening a customer file remains disabled (gates unchanged).

## Revision 2026-12-17: control channel, file commands, prepared editor
This supersedes the broker and the "same-user UNO pipe" section above, which understated the risk.

**Finding.** LibreOffice always creates `OSL_PIPE_<user SID>_SingleOfficeIPC_<md5 of the profile URL>` and processes command lines received on
it, including `--accept`. A program of the same user could therefore open a full UNO endpoint in a running restricted editor whether or not the
application passed `--accept` (reproduced on 26.8.3; TEST-EMB-25 keeps it reproduced as a control).

**Design now.** No `--accept` and no broker process. `engine/editor_agent.py` is loaded into soffice.bin as a start-up job and talks over two
anonymous pipe handles duplicated into the process while it is suspended. `engine/embed/agent.py` gives the instance pipe the access list
`D:P(A;;GA;;;SY)(A;;RC;;;OW)` as soon as it appears, for every process of the launch (LibreOffice restarts itself once on a new profile), and
no document is created before the second process is connected and locked. The locking connection is closed at once: held open, it blocks
LibreOffice.

**What is demonstrated:** the attack is refused before a document exists and while one is open; the command list, names and arguments are
allowlisted; when the application's end of the channel closes, the editor writes a recovery copy if modified and ends.
**What is not claimed:** protection in the interval between pipe creation and the lock (about a millisecond of polling); protection against a
same-user program that debugs or injects into the process; anything about other LibreOffice versions. These need an owner decision and an
independent review before commercial release. Stronger alternatives: a LibreOffice build without the instance pipe, or LibreOfficeKit (option B).

**File commands.** Save, Save As, PDF export and Close given inside the editor are turned into requests that the page executes with the product's
dialogs. Open, New and other commands that create windows are refused; Ctrl+O and Ctrl+N are consumed by a key handler because they are
dispatched past frame interceptors. Save writes a copy, publishes it atomically, and only then marks the document saved.

**Prepared editor.** At most one spare, started when an editor screen is shown, only if `core.memory_budget` admits 450 MB, ended after 240 s
or when memory is short, used for one document. Measured on the development computer in the test host, 25 runs each: warm p50 0.56 s, p95 0.60 s,
max 0.63 s; cold p50 3.61 s, p95 6.43 s, max 6.48 s; editor working set 113 MB idle, 208 MB (p50) with an empty Writer document.
