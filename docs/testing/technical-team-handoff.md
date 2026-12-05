# Handoff to the technical team: the external tests that unblock features
Written 2026-12-05. Everything here is **NOT RUN**. Nothing below may be run on the owner's development computer.

## What you are unblocking
| Feature in the product today | State | Needs |
|---|---|---|
| New Word, Excel, PowerPoint documents; save templates | Refused | Test 1 |
| PDF tools and text recognition on the user's own files | Refused | Tests 4 and 5, then a reviewed code change |
| Opening existing documents, Save As, recovery | Switched off | Tests 1 and 4, genuine Office files (test 6) |
| Macro execution | Switched off | Test 4 in full, including ISO-02 |

A passing test does not switch anything on. Each gate is a code constant that changes only in a reviewed commit with the owner's written approval.

## You need
- A disposable Windows 11 x64 VM with snapshots, an isolated network and an administrator account.
- LibreOffice 26.8.3 and Tesseract (installed for all users), from offline media.
- The repository at the commit you are testing, and the installer package built from it.
- Synthetic files only. No customer or personal documents.

## Tests, in order
| # | Test | Procedure | Pass means | Time (estimate) |
|---|---|---|---|---|
| 1 | Firewall rules and packet capture | [firewall-network-isolation.md](firewall-network-isolation.md) | The baseline shows the requests, and with rules nothing from LibreOffice reaches the test server | 1 day |
| 2 | Second Windows account | [cross-user-verification.md](cross-user-verification.md) | The second user cannot reach the application | 2 hours |
| 3 | Offline clean VM | [offline-clean-vm.md](offline-clean-vm.md) | Install and use with no outbound traffic | half a day |
| 4 | Isolation probes ISO-01 to ISO-06 | [isolation-verification.md](isolation-verification.md) | Each probe denied while the unrestricted control succeeds | 1 day |
| 5 | Restricted PDF and recognition worker | below | As listed | half a day |
| 6 | Genuine Office and VBA files | [macro-compatibility.md](macro-compatibility.md), [manual-document-checklist.md](manual-document-checklist.md) | Recorded per file | 1 day |

## Test 5: the restricted worker
Run, from the repository root in the VM:

```powershell
.venv\Scripts\python.exe scripts\experiments\low_integrity\worker_boundary.py reports\vm-worker
```

Send back `reports\vm-worker\worker-boundary.json`. Measured on the development machine (2026-12-05), to compare with:

| Location | Normal token | Restricted token |
|---|---|---|
| Folder private to the user | read, list, write | nothing |
| `C:\Users\Public` | read, list, write | nothing |
| Ordinary folder on `D:\` | read, list, write | **read, list** |
| Folder the `Users` group may read | read, list, write | **read, list** |
| PDF worker with the interpreter in the user's profile | works | does not start |
| PDF worker with interpreter, libraries and code copied to granted folders | works | works |

So the token alone is **not** enough: a hostile file that took over the worker could still read what `Users` may read, and the token does not restrict the network.

Also record on the VM, by hand:
1. The same with a per-machine install under `Program Files`.
2. Outbound connection from the restricted worker, with and without a program firewall rule on the worker's `python.exe` (or the packaged executable).
3. Whether the restricted worker can open another process of the same user.
4. For recognition: whether Tesseract runs as a child of the restricted worker.

## What to send back
For each test: PASS, FAIL or NOT RUN for every step, the logs, the capture files, Windows and LibreOffice versions and the commit. Do not summarise a skipped step as passed.

## Test 6: parser workers (added 2026-12-05), isolated VM only
1. Unpack the alpha package; `scripts\security\firewall\IoaiWorkerFirewall.ps1 -Action Plan -AppDir <folder>\app`.
2. Start a packet capture. Run `scripts\experiments\low_integrity\appcontainer_worker.py <evidence folder>` without rules.
3. As administrator: the same script with `-Action Install -Apply`, then `-Action Status` (expect 4 of 4).
4. From the packaged `InnovativeOfficeAI.exe` and `tesseract.exe`, confirm that no outbound or inbound traffic appears
   and that the application window still works (loopback). Include UDP, DNS and an SMB path.
5. `-Action Remove -Apply` and confirm `Status` reports 0 of 4.

Send back the capture, both JSON result files, the script output and the Windows version. The experiment's probes use the
development interpreter, so step 2 does not by itself prove anything about the packaged executable.
