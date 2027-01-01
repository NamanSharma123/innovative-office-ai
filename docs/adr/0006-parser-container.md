# ADR 0006: AppContainer for the PDF, picture and recognition parsers
Status: **Implemented.** 2026-12-07. Owner instruction of this date: integrate AppContainer workers for PDF and OCR and enable user files once the mandatory requirements pass. Independent security assessment has **not** been done.

## Decision
User-chosen PDF and picture files are parsed only by a worker that runs in an AppContainer inside a job object. The application proves this on the running computer before it offers the tools; if the proof fails for any reason, no file dialog opens and no parser runs.

This does **not** apply to LibreOffice. ADR 0002 measured that AppContainer cannot run it; ADR 0005 and the document-opening and macro gates are unchanged.

## Design (`jobs/appcontainer.py`, `jobs/parser_boundary.py`, `jobs/isolation_probe.py`)
- **Identity:** a container with no capabilities that reach the network, under one of eight fixed names (a named mutex gives each running job its own). The profile is deleted and created again for every job.
- **Runtime access:** one private capability, `innovativeOfficeAI.parserRuntime`, is granted read and execute on the program folders only. The installer grants it on `<install>\app`; `scripts/dev/grant_parser_runtime.py` grants it on a developer's runtime folders.
- **Files:** the parent copies each input (size limited, regular files only) into a new per-job folder, the only place the container may write. The parent takes back only the expected output names, as plain files with one link, and publishes them itself. Originals are never given to the worker.
- **Limits:** memory, process count and processor time from the job object; wall-clock timeout and cancellation from the supervisor; window and clipboard restrictions; closing the job kills everything. The PDF worker may not create processes. The recognition worker may, because it must start Tesseract; that child stays in the same container and job.
- **Handles:** only the two protocol pipes and a null error handle are inherited.
- **Verification:** `ParserBoundary.verified()` runs a probe in the container once per application run and worker type: a file outside cannot be read, listed or written; a loopback connection is refused; its own folder is writable; the parser libraries load; where required, a child process is refused.

## Packaged program: a failure found and fixed (2026-12-07)
In the packaged program PDFium did not start inside the container (Windows error 1114), so the self-check failed and the program refused PDF and picture files. Cause, reproduced in a minimal frozen program: the worker pointed its standard output at `NUL`, which closed the handle the process had been started with. Marking that handle "protect from close" before the redirect fixes it (`jobs/worker_main.py`). Containment is unchanged. Ruled out by experiment: access lists, job limits, environment, DLL search path, thread-local slot use, executable resources and startup hooks. Why ordinary Python is unaffected was not investigated.

## Null device closed to a container (2027-01-01)
On hosted Windows Server the system refuses `NUL` to a container, so the worker ended at its start and PDF stayed off. The worker now falls back to its error output, which every launcher points at that device, and recognition gives Tesseract an empty pipe instead of `NUL`. `scripts/dev/diagnose_parser_container.py` shows such causes.

## Internal review, 2026-12-07 (a read-only AI agent; not an independent assessment)
No direct escape found. Fixed, with tests TEST-ISO-09..11: size limits on the files the application reads back (4 MB text, 32 MB preview); a disk limit per job; checks of every value a parser returns; a failed self-check is retried after 30 s instead of lasting the whole run; more container names; the container's entry is removed from a job folder after the job; nothing is used if the processes of a job cannot be confirmed gone. Recorded below as residual: drives without access lists, the loopback-only network check, and the content of the files a parser produces.

## Measured on this computer (Windows 11; one computer only)
Source: `tests/security/test_parser_boundary.py` (TEST-ISO-01..11) and real-window audits `reports/pdf-product-20261207/`, `reports/ocr-product-20261207/`.
Packaged: `scripts/packaging/verify_alpha.py` (`reports/verify-alpha-20261207.log`) and the installed window driven from outside (`scripts/qa/installed_app_check.ps1`, `reports/installed-app-20261207/`).
Self-test about 2.6 s once; PDF information 0.57 s; preview 0.68 s; Hindi and English recognition of one page 2.24 s.

## Residual items, not covered by this boundary
| Item | What was observed | Still unknown |
|---|---|---|
| UDP send | `sendto` reports success inside the container. A loopback receiver got nothing. | Whether a datagram to another host leaves the computer. Needs a packet capture. |
| Listening socket | `bind` and `listen` succeed. | Whether anything outside the container can connect. |
| System files | Files readable by all applications (for example the `hosts` file) can be read. | Same for any folder an administrator has opened to `ALL APPLICATION PACKAGES`. |
| DNS, SMB, HKCU write | Refused in the probe run. | One computer, one Windows build. |
| Other users, other Windows editions, clean machine | NOT RUN. No second account was created, by the owner's instruction. | |
| Drives without access lists (FAT32, exFAT: USB sticks, cards) | Not tested. Windows access checks cannot apply there. | A parser that has been taken over could probably read or change files on such a drive. |
| The self-check's network step | It tries a loopback connection, which any AppContainer is refused. | It is no evidence about connections to other computers. |
| Files the parser produces | A parser that has been taken over controls the content of the PDF, ZIP or text it returns. | The application checks names, sizes and kinds, not meaning. |
| Kernel or AppContainer escape | Not defended by this design. | |

## Development computers
`scripts/dev/grant_parser_runtime.py` gives the capability read and execute on three folders: the development Python, the virtual environment's `site-packages` and `apps/backend` (checked 2026-12-07: no other grant). To remove them: `icacls <folder> /remove *<capability SID>`.

## Rejected
Low integrity (does not stop reading); restricted token (ADR 0005: needs firewall rules for the network and leaves readable folders); no containment (previous state, files refused).
