# ADR 0014: The live editor on Windows and Ubuntu (DRAFT, needs owner and independent security review)
Status: **Draft, 2027-01-01.** Ubuntu: implemented and run on hosted machines. Windows: prototype; only Writer has run in its container. This is the author's own description, not a review.

## Decision
The Mac's live editor is used on all three systems: the same page, service and editor source (`apps/desktop/native/macos_office.cpp`), with a private copy of LibreOffice. An installed LibreOffice is never used. On Windows the editor of ADR 0009 stays whenever the private engine is not part of the installation.

Only documents made by the application are opened. Opening files from elsewhere stays off behind ADR 0003, and nothing here changes that gate.

## How each document is closed in
| | Ubuntu (`jobs/linux_office.py`) | Windows (`jobs/windows_office.py`) |
|---|---|---|
| Walls | Landlock and seccomp, put up before the engine is loaded | AppContainer without network rights, job with one process, no child processes |
| Files | Program files, fonts and this document's folder | The same, by rights given to the container and taken back afterwards |
| Memory | 2 GB limit | 2 GB limit |
| Check before the engine loads | File outside, network and new process must all be refused | The same; any other answer ends the process |
| A request that hangs | Ended after 35 to 40 seconds | The same |
| Engine files | Checksum of every file, pinned | The same; **read on one machine only**, a second must confirm it |

## Windows: one thread for LibreOffice
LibreOffice keeps its windows on a thread of its own. While that thread waits for the program's lock it does not answer window messages, because LibreOffice starts it in COM's multithreaded mode. Opening a sheet or a presentation from another thread holds the lock and waits for such an answer, so both stop. This was read from the stacks of a hosted run (commit 6e58896). All work therefore runs on that one thread, on a second stack. NOT RUN on Windows yet.

The mode meant for a single thread (`unipoll`) was tried and crashes on Windows.

## Windows: one function of the engine is replaced in memory
LibreOffice 26.8.3 draws every worksheet on a surface of one pixel on Windows, because the function that should set the size exists only for Linux. The editor sends calls of it to the engine's own working function, in its own process, before the engine starts and while the walls are already up. No file of the engine changes. The place is found by its exported name and must begin with the expected bytes; if not, Sheets does not open. The memory is never writable and executable at once. Worksheets are drawn with it on hosted Windows (f88341f). A later LibreOffice needs this looked at again.

## Windows: services used outside the container
- **Printing.** The application does not read a PDF. The parser's container (ADR 0006) turns one page at a time into plain pixels, and the size it reports must match the bytes it gives. NOT RUN with a real printer.
- **Spelling.** Windows' own checker gets the words of the document, in the application's process. Nothing is added to its dictionary.
- **Show in folder.** A direct call to the shell with a checked path. No command line is built.
- **Recovery copies.** Encrypted; the key file is protected for the Windows account (DPAPI).
- **Window name.** The page learns from the browser's name which editor to show. It is not a secret and grants nothing: every request still needs the session's credential.

## Remaining risks
| Risk | State |
|---|---|
| A flaw in the Windows or Linux kernel lets the engine out | Accepted for documents the application made itself; must be judged again before ADR 0003 opens |
| Programs of the same user can read the open document's folder | As on the Mac; not solved by these walls |
| Spelling runs in the application's process | Words only, limited in length and number; needs review |
| The container's right to read program files is given at installation | Needs review with the installer |
| Windows versions other than the hosted server | NOT RUN |
| Real keyboards, several monitors, screen scaling, screen readers | NOT RUN on both systems |

## Before this is accepted
1. Windows: all three kinds open, save and print in the real window, on Windows 11.
2. Packet capture on both systems while editing.
3. Second confirmation of the Windows engine's checksum.
4. Independent review of this page and the code it names.
