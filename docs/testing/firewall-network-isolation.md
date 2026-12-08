# Firewall network isolation test (ADR 0004)
For: the technical team. Status: **NOT RUN.** The owner approved the VM test on 2026-12-08 (D1). The rules have never been installed anywhere. **Do not run `-Apply` on any machine until the owner has approved it, and never on the owner's development machine.** Use an isolated test VM.

What is being tested: that program-specific outbound/inbound block rules for every LibreOffice program stop the requests that LibreOffice's own settings do not stop (linked video in PPTX/ODP), without affecting the application's localhost traffic, the UNO pipe, or other programs. Blocking is proven **only** by the capture, not by the product's status check.

## 0. Where this can run, and the short way
Checked on the owner's computer on 2026-12-08 (read-only): Windows 11 Home, 7.7 GB RAM with almost none free,
VirtualBox registered but its program folder empty, only Linux virtual machines and media. **A Windows test VM is
not possible there** without reinstalling a hypervisor and downloading Windows, which need separate confirmation.
Use a collaborator's disposable Windows 11 x64 computer or VM: no personal files or sign-ins, synthetic documents
only, an isolated network, and a snapshot or reinstall afterwards.

1. On a development computer: `.venv\Scripts\python.exe scripts\packaging\build_engine_pack.py`; record the
   SHA-256 of `build\alpha\InnovativeOfficeAI-engine-26.8.3-win64.zip`.
2. On the test computer: check the SHA-256, extract, and copy `Test-EditorProtection.ps1` there.
3. Start a web server on a second lab machine, then in an elevated PowerShell:
   `powershell -ExecutionPolicy Bypass -File Test-EditorProtection.ps1 -Package <folder> -TestHost <address>
   -TestPort 8080 -Report <new folder> -IUnderstandThisIsATestComputer`
4. Return the report folder and the server log privately. Items it marks NOT RUN, and sections 2 to 7 below,
   still have to be done: **the script alone is not acceptance.**

## 1. Lab
Same isolated lab as `docs/testing/external-content-capture.md` (isolated switch, `CANARY` host with a fixed address and a name in the VM's hosts file, switch-side capture, in-VM `pktmon`). In addition:
- CANARY must listen on **IPv4 and IPv6**, on HTTP 8080, HTTPS 8443 (any certificate; a failed handshake still shows the attempt), UDP 5353 (a logging listener) and, optionally, SMB 445.
- Windows 11 x64 VM, snapshot `clean-before-ioai`, then the engine package (section 0) and the application from approved media. Also install an ordinary LibreOffice, to show it is not affected. Snapshot `ready-no-rules`.
- A standard user (daily account) and an administrator (for the install step only).
- `curl.exe` (built into Windows 11) as the "other program" control.

## 2. Baseline without rules (positive control, required)
1. `Status` must say not protected:
   `powershell -File scripts\security\firewall\IoaiEngineFirewall.ps1 -Action Status -ProgramDir "C:\Program Files\Innovative Office AI\LibreOffice\program"` → exit 12, `STATE: NOT PROTECTED`.
2. Application: `GET /api/v1/engine/` shows `network_protection: missing`.
3. Generate fixtures against CANARY (`scripts\security\external_content\make_fixtures.py`, see the capture procedure). Open **`pptx-media`** and **`odp-media`** with `open_fixture.py hardened <file>` and wait 60 s, with the capture running.
4. **Expected:** CANARY log shows requests with user agent `NSPlayer/… WMFSDK/…` from the VM, and the capture shows them leaving `soffice.bin`. **If nothing arrives, the lab is invalid; stop.** A block result means nothing without this.
5. Also record: `curl.exe http://canary.lab.test:8080/ctl` works (other-program control).

## 3. Preview the rules (read-only)
`... -Action Plan -ProgramDir ...` lists 64 rules (32 programs × 2) and says "Nothing was changed". Check the list contains only LibreOffice programs.

## 4. Install (administrator, after owner approval)
Elevated PowerShell on the VM:
`powershell -File scripts\security\firewall\IoaiEngineFirewall.ps1 -Action Install -ProgramDir "C:\Program Files\Innovative Office AI\LibreOffice\program" -Apply` → exit 0, "Installed and verified". Check exit codes: without `-Apply` exit 13; non-elevated exit 10; bad folder exit 11.
Take snapshot `rules-installed`. In the **standard user** session: `... -Action Status ...` → exit 0; application `GET /api/v1/engine/` → `protected`.
Check scope: `Get-NetFirewallRule -DisplayGroup 'Innovative Office AI - engine network isolation' | Measure-Object` is 64; no rule outside that group was added (compare `Get-NetFirewallRule` count before and after, minus 64).

## 4a. The product's own setup paths (added 2026-12-08; mandatory)
Until 2026-12-08 the product's check expected a status value that Windows never returns, so it could never report `protected`. **This section is the first real confirmation of the fix.** Restore `ready-no-rules` before each row and install the alpha package from approved media.

| # | Action | Expected |
|---|---|---|
| 1 | Standard user: Writer screen > **Set up protection** > Continue; give an administrator password at the Windows prompt | Prompt names Windows PowerShell; screen ends with "Protection was set up and checked"; New Writer, Sheets and Slides buttons appear |
| 2 | Same, but refuse the prompt | "Administrator permission was not given. Nothing was changed."; 0 rules |
| 3 | **Check again** with rules present; time it | `protected` in under 60 s; record the seconds on this VM and on a slow one |
| 4 | Disable one rule, Check again, then **Repair protection** | `ineffective`, then `protected`; 64 rules |
| 5 | **Remove protection** | 0 rules; screen returns to "not set up" |
| 6 | `Install.ps1 -EditorProtection` (not elevated, then elevated, then silent with `-LogFile`) | Exit 0 and `protected`; refusing the prompt gives exit 3 with the program installed |
| 7 | `Uninstall.ps1` without the switch, not elevated | No prompt; rules kept; message with the removal command |
| 8 | `Uninstall.ps1 -RemoveEditorProtection` (not elevated, then elevated) | 0 rules of the group; no other rule changed. A plain uninstall, even elevated, keeps them |
| 9 | Export all rules before row 1 and after row 8 (`netsh advfirewall export`) and compare | Identical apart from none of the group's rules |
| 10 | While protected: browser, Windows Update check, Git over HTTPS, VPN if available | All work as before |
| 12 | Install a third-party firewall that registers with Windows Security, with the rules present | Check reports `ineffective`; capture confirms whether the rules are still enforced |
| 11 | While protected: create, type Hindi and English, save, close, reopen a DOCX, XLSX and PPTX in the editor window | Record each; this is the first end-to-end editor test in the product |

## 5. Protected runs (capture each)
| # | Action | Expected |
|---|---|---|
| 1 | `open_fixture.py hardened` on `pptx-media`, `odp-media`, all other 18 fixtures; 60 s each | **No request at CANARY** (HTTP), no connection attempt visible in the capture from any LibreOffice process |
| 2 | Same with the **permissive** profile (`open_fixture.py permissive`) on the image/linked-sheet fixtures | **No request**: the firewall, not the settings, is now what stops them. This is the strongest evidence |
| 3 | Headless engine: `pytest tests\engine\test_external_content.py -k headless` (uses loopback, so the firewall does not apply; run it to confirm results are unchanged and nothing else appears in the capture) | unchanged |
| 4 | IPv6: CANARY's IPv6 name in fixtures (`make_fixtures.py` with an `http://[fd00::10]:8080` base) | no request, no IPv6 SYN |
| 5 | HTTPS: base `https://canary.lab.test:8443` | no TLS ClientHello, no SYN |
| 6 | Child process: run LibreOffice's own `python.exe` from the program folder to connect to CANARY: `"C:\Program Files\Innovative Office AI\LibreOffice\program\python.exe" -c "import socket;socket.create_connection(('canary.lab.test',8080),5)"` | **blocked** (error), because that program is covered |
| 7 | UDP/DNS: use a **second canary name that resolves only through the lab DNS server and is NOT in the hosts file** (`dns.canary.lab.test`), because a hosts-file name sends no query and would look like a pass. Build a PPTX/ODP linked-video fixture and a linked-image fixture with that name and open them with `hardened` | **Record** whether queries for that name appear in the capture and **which process** sent them (the DNS Client service is expected; this is an open gap). Also record whether WinHTTP auto-proxy (WPAD) lookups appear |
| 8 | UNC/SMB: a fixture with a `\\canary.lab.test\share\x.png` link, CANARY listening on 445 | **Record** whether any SMB or NTLM traffic appears (expected gap: the kernel sends SMB) |
| 9 | WebDAV: `http://canary.lab.test:8080/webdav/` | Record |
| 10 | Other program unaffected: `curl.exe http://canary.lab.test:8080/ctl` | still works |
| 11 | Application works: start the app, create Writer, Sheets, Slides documents; the editor opens; `GET /health` with the token works | all work (UNO uses a pipe; localhost is not filtered) |
| 12 | Loopback: `curl.exe` to a local listener on 127.0.0.1 from `python.exe` of LibreOffice | **Record** (loopback is not filtered by Windows Firewall; expected to succeed) |

Also observe, and record: clicking an http hyperlink in a document starts the default browser (outside the program rules; the user's own action).

**Product status check on a Group-Policy-managed machine (optional, domain-joined VM):** set the policy "Apply local firewall rules" to No for the Public profile, and confirm the application reports `ineffective` while `Get-NetFirewallRule` still lists the local rules.

## 6. Fail-safe checks
| # | Action | Expected |
|---|---|---|
| 1 | Disable one rule: `Disable-NetFirewallRule -DisplayName 'Innovative Office AI: block soffice.bin (outbound)'` (admin) | `Status` exit 12; application shows `ineffective` within 30 s (cache) or after restart |
| 2 | With rule disabled, open a clean synthetic document through the application (needs the test-only enabling used by the team; the product keeps opening off) | refused: HTTP 503 `unavailable`; no editor started |
| 3 | Re-enable it | back to `protected` |
| 4 | Turn the Public profile off (`Set-NetFirewallProfile -Profile Public -Enabled False`, then back on) | `ineffective` |
| 5 | Copy LibreOffice's program folder elsewhere and run the script against it without installing | `Status` exit 12 |

## 7. Install, upgrade, repair, uninstall
1. Run Install twice: still 64 rules (idempotent).
2. Simulate an update to another folder: `Status` against the new folder exits 12 until Install is run for it.
3. `-Action Remove -Apply` (elevated): group has 0 rules; `Get-NetFirewallRule` total is back to the pre-install count; `Status` exit 12; application `missing`.
4. Restore the snapshot. For OEM: install on a golden image, generalize (sysprep), clone to a second VM; `Status` exit 0 on the clone without running anything.

## 8. Evidence to return
Captures (`<test>-<UTC>.pcapng`), CANARY logs, outputs of every command above with exit codes, `Get-NetFirewallRule` counts before/after, snapshot names, Windows and LibreOffice builds, commit, tester, date, and SHA-256 of each file. Keep them private.

## 9. Pass and fail
- **PASS (for the isolation claim on this configuration only):** the baseline shows traffic; rows 1, 2, 4, 5, 6 show none; rows 10, 11 work; section 6 fails safe; section 7 clean.
- **FAIL:** any request from a LibreOffice process to CANARY with rules installed; any rule outside the group; application or pipe broken; a fail-safe check not refusing.
- **RECORDED, not pass/fail (decisions for the owner):** DNS (row 7), SMB (row 8), WebDAV (row 9), loopback (row 12).
- **INVALID:** the baseline shows no traffic.

## 10. Cleanup
`-Action Remove -Apply`, restore `clean-before-ioai`, delete captures from the VM, remove the hosts entry, stop CANARY.
