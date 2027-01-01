# Threat model for Mac: decision sheet for the owner

Prepared 2026-12-31. **Not approved. The development assistant cannot approve it.** Full model: `threat-model.md`. This sheet covers the Mac application only; `approval-brief.md` is the older Windows brief.

## Protections that tests confirmed on one Apple M1 Mac

| Threat | Protection | Test |
|---|---|---|
| Another program or web page calls the application | Local address only, a secret for each start, page scripts cannot call Python | `tests/native/test_macos_shell.py`, `tests/native/test_local_network.py` |
| A harmful PDF or picture | Read by a separate process in a macOS sandbox | `tests/native/test_macos_parsers.py` |
| The office engine is misused | Runs in a sandbox without network and refuses to start without it | `tests/native/test_mac_package.py` |
| Data leaves the computer | No outside connection seen while the application ran | `tests/native/test_mac_package.py` |
| Another account on the Mac reads the data | Private folders, encryption, own Keychain entries | `tests/security/test_mac_accounts.py` |

## Risks that remain

| # | Risk | State |
|---|---|---|
| R1 | Office files from elsewhere can attack the engine | Opening them stays off (ADR 0003) |
| R2 | Macros can harm the user's files | Macros stay off; isolation is not tested |
| R3 | The application has no Developer ID, so users cannot confirm who made it | Needs an Apple Developer account |
| R4 | No independent security review or penetration test exists | Needs an outside reviewer |
| R5 | Tested on one Mac, with two home folders and not two real accounts | Needs a clean Mac |
| R6 | Programs running as the same user can reach the user's files | Accepted limit of a desktop application, unless the owner decides otherwise |

## Decisions asked of the owner

1. Do you accept this model as the description of the threats for the Mac application?
2. Do you accept R5 and R6 for development builds?
3. Do you agree that R1 to R4 must be closed before any release to customers?

| | |
|---|---|
| Owner's decision | |
| Name and date | |
| Independent reviewer, result and date | |
