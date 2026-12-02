# Manual document functionality checklist (P1-10)
Status: **NOT RUN.** Nothing below has been done by a person. Automated checks that cover part of it (a script editing through LibreOffice's API) do not replace typing by hand.

**Synthetic files only.** Create every file in a new, empty test folder such as `C:\IOAI-Test\manual` (not Documents, Desktop or Downloads). Use only text written for this test. Do not open any existing document, and do not use the application's Open or Recent: they are disabled.

## Setup
| Item | Record |
|---|---|
| Tester, date | |
| Windows build, display scale | |
| LibreOffice version (must be 26.8.3) | |
| Application commit | |
| Test folder | |

Start the application, then for each section create the document with its **New** button and save it in the test folder.

## Test text
Copy these exactly. Do not substitute other text.
- English: `The quick brown fox 12345 - Test #1`
- Hindi: `नमस्ते दुनिया — सरकारी पत्र २०२६ क्षत्रिय श्रद्धा`
- Mixed Unicode: `Ünïcödé ñ ç ß, 中文, العربية, 😀, ₹ 1,234.50`

## A. Writer (DOCX)
| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| A1 | New Writer document: window opens with a blank page, within about 10 s | Writer window with the file name in the title | | |
| A2 | Type the three test texts, one paragraph each | Characters appear as typed; Hindi conjuncts joined, no empty boxes | | |
| A3 | Apply bold, italic, underline, a heading style, a bullet list and a numbered list | Formatting visible | | |
| A4 | Insert a 2x3 table and type values | Table visible | | |
| A5 | Save (Ctrl+S) and choose to keep the Word format when asked | No error | | |
| A6 | Close the document, then close the LibreOffice window | Window closes; the application stays usable | | |
| A7 | Look for `.~lock` files in the test folder | None left | | |
| A8 | Reopen the file **by double-clicking it in the test folder** (not through the application) | Same text, formatting, table | | |
| A9 | Open it in a second program if you have one (for example WordPad cannot show DOCX; use a Word viewer or Word, if licensed) | Text and Hindi intact. Write NOT RUN if none | | |

## B. Calc (XLSX)
| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| B1 | New Sheets document | Calc window opens | | |
| B2 | A1 = `2`, A2 = `3`, A3 = `=SUM(A1:A2)*7` | A3 shows 35 | | |
| B3 | B1 = the Hindi text, B2 = the mixed Unicode text | Text complete | | |
| B4 | Change A1 to `10` | A3 shows 91 | | |
| B5 | Format A3 as currency; widen column B | Formatting visible | | |
| B6 | Save as XLSX (keep format) and close | No error | | |
| B7 | Reopen by double-clicking | Values, the formula `=SUM(A1:A2)*7` and text intact; change A1 to `1` and A3 becomes 21 | | |

## C. Impress (PPTX)
| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| C1 | New Slides document | Impress window opens | | |
| C2 | On slide 1 type a title (English) and a text box with the Hindi text | Text visible | | |
| C3 | Add slide 2 and slide 3; put the mixed Unicode text on slide 2 | Three slides in the panel | | |
| C4 | Start the slideshow (F5), advance, and press Esc | Slides show; no network prompt appears | | |
| C5 | Save as PPTX (keep format), close | No error | | |
| C6 | Reopen by double-clicking | Three slides, text intact | | |

## D. Fidelity and Hindi/Unicode
| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| D1 | Compare the text on screen in each reopened file with the test text, character by character | No missing or changed characters | | |
| D2 | Hindi: check conjuncts (क्षत्रिय, श्रद्धा) and the dash | Correct shapes | | |
| D3 | Record which fonts LibreOffice used for Hindi and for `中文`/`العربية` | A font name for each; boxes or `?` are a FAIL | | |
| D4 | Right-to-left text: confirm the Arabic line is displayed right to left | Correct direction | | |
| D5 | Save each document under a name containing Hindi, for example `परीक्षण.docx` | File saves and reopens | | |

## E. Shutdown and cleanup
| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| E1 | With a document open and unsaved, close the **application** window | LibreOffice stays open with your document (by design: unsaved work is not discarded). Write down what you see | | |
| E2 | Close LibreOffice. In Task Manager look for `soffice`, `python`, `msedgewebview2` belonging to the application | None remain after both are closed | | |
| E3 | Close LibreOffice first, then the application | Application still works until closed; no error dialog | | |
| E4 | End `soffice.bin` in Task Manager while the application is open, then create another document | Application shows an error or opens the new document; it does not freeze | | |
| E5 | Start the application twice | Behaviour is sensible; record what happens | | |

## F. Security observations (record, do not experiment)
| # | Observation | Result |
|---|---|---|
| F1 | Did any dialog mention macros, links, updates or the network? Write its exact text | |
| F2 | Is the application's Open or Recent button disabled or refused? | |
| F3 | Did any unexpected window or browser open? | |

## Result
Mark each section PASS, FAIL or NOT RUN. A single unexplained FAIL in A, B or C keeps P1-10 open. Send the filled copy, with screenshots of any FAIL, to the team lead. Delete the test folder afterwards.
