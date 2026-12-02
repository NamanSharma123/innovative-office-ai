# External content: network capture on a clean VM (R-078, P1-14)
For: the technical team. Status: **NOT RUN.** What exists so far: requests to one **loopback** HTTP test server, seen in automated tests (`tests/engine/test_external_content.py`). That cannot see DNS, UDP, other hosts, UNC/SMB/WebDAV paths, proxies, or traffic of other processes. This procedure produces the real capture.

Result so far, for context: with the hardened profile every spreadsheet and presentation fixture was blocked **except a linked video in PPTX and ODP, which Windows Media Foundation requests from inside LibreOffice**. Do not treat the application as protected against that until a control exists (ADR 0003, layer 6).

## 1. Lab
| Item | Requirement |
|---|---|
| Machine | A Windows 11 x64 VM, restored from a snapshot named `clean-before-ioai`. A generalized or freshly installed image with Windows updates already applied, **no application and no LibreOffice yet**. Record its build |
| Network | An isolated virtual switch with no route to the Internet or to your company LAN. The VM can reach only a second lab machine, `CANARY`, which has a fixed address and the name `canary.lab.test` in the VM's hosts file. Also point DNS at a lab resolver that logs queries, or leave DNS unreachable (queries are still visible in the capture) |
| CANARY | Any machine on that switch that can run a logging HTTP listener on port 8080 (for example `python -m http.server 8080` with its console log kept) and, separately, a logging listener on port 445 is **not** needed. Record every connection |
| Capture | **Primary:** capture on the virtual switch or the CANARY side (Wireshark/tcpdump, mirror port or Hyper-V port mirroring), so the VM cannot tamper with it. **Secondary, inside the VM:** `pktmon` (built into Windows 11, no install) |
| Installed on the VM | LibreOffice **26.8.3** (all users, `Program Files`), the application's Python and files copied from approved media. No browser sign-in, no Microsoft account |

Do not use a machine with real documents, saved credentials or a domain account. Do not give the VM Internet access "just for a moment".

## 2. Prepare (on the VM, before capture)
1. Create `C:\IOAI-Test\fixtures`. Generate the fixtures, giving the CANARY name:
   ```powershell
   .venv\Scripts\python.exe scripts\security\external_content\make_fixtures.py C:\IOAI-Test\fixtures http://canary.lab.test:8080
   ```
   20 fixtures are written (13 XLSX, ODS, PPTX, ODP; 7 DOCX and ODT) with `MANIFEST.txt`. Every fixture asks for its own path, so each request names the file that caused it.
2. Create a normal user profile, sign in with it once, and start nothing else.
3. Snapshot as `ready-to-capture`.

## 3. Positive control (required before any "blocked" result)
A capture needs cases that **do** produce traffic, otherwise silence proves nothing. The permissive profile switches link blocking off and marks the folder trusted, which is the only way these fixtures reach the network.
1. Start the capture and the CANARY listener. Note the UTC time.
2. For each fixture:
   ```powershell
   .venv\Scripts\python.exe scripts\security\external_content\open_fixture.py permissive C:\IOAI-Test\fixtures\<folder>\<file>
   ```
   Wait 60 seconds with the window showing, then close LibreOffice. Do not click anything in the document.
3. Stop the capture.

**Pass:** the capture shows a DNS query or connection for `canary.lab.test`, or a CANARY log line, for the image, linked-sheet, linked-range, external-reference and `WEBSERVICE` fixtures. A fixture that shows nothing in the permissive run is **not testable** here and must be reported as such. **INVALID:** no request for any fixture. The lab or the profile is wrong; fix it and repeat. Do not continue to section 4.

## 4. Protected run
Restore `ready-to-capture`, so no earlier state is carried over. For each of the 20 fixtures:
1. Start capture (switch side, and in the VM `pktmon start --capture --pkt-size 0`). Note the UTC time.
2. **Visible editor with the application's hardened profile:**
   ```powershell
   .venv\Scripts\python.exe scripts\security\external_content\open_fixture.py hardened C:\IOAI-Test\fixtures\<folder>\<file>
   ```
   Wait 60 seconds with the window showing. Do not click links. Close LibreOffice. The application's own Open is disabled, so this launcher stands in for a user opening the file inside LibreOffice, which a user can do.
3. **Headless engine:** run `.venv\Scripts\python.exe -m pytest tests\engine\test_external_content.py -k headless -q`. It uses a loopback listener on the VM, not the canary. Run it inside the capture so that the VM-side capture shows whether the engine also contacts anything else.
4. Stop capture. Name the files `<fixture>-<path>-<UTC>.pcapng` and save them with the CANARY log.

Also run these on their own, each with its own capture, and only with a throw-away account:
- **UNC:** a copy of `ods-image` or `pptx-image` edited so the link is `\\canary.lab.test\share\x.png`. Windows may send credentials to a UNC target automatically. Record any SMB (445), WebDAV or NTLM traffic.
- **WebDAV:** `http://canary.lab.test:8080/webdav/`.
- **Media protocols:** a linked video using `mms://` and `rtsp://` addresses. Record what appears.

Create these by editing the link text in **copies** of the generated files. Keep the originals.

## 5. Analyse
For each capture list: DNS queries, TCP SYNs, UDP flows, destination, **source process** (from `pktmon` process info or from `netstat -ano` snapshots taken during the run), and the HTTP User-Agent seen by CANARY.

| Expected for a protected fixture | |
|---|---|
| No DNS query for the canary name, no connection to its address, no SMB/WebDAV/NTLM traffic | PASS |
| Any such traffic from `soffice.exe`, `soffice.bin` or any other process | **FAIL**, even if it looks harmless |
| Traffic from Windows itself (time sync, update, telemetry) unrelated to the canary | Record separately as "OS-owned traffic"; it is not a pass or fail but must be listed |

Known expectation from the loopback tests: `pptx-media` and `odp-media` **fail** with `NSPlayer/WMFSDK` requests. A result that differs from this (more or fewer failures) is itself a finding.

## 6. Evidence to return
Captures, CANARY logs, the `MANIFEST.txt`, build numbers (Windows, LibreOffice, commit), VM snapshot names, tester, date, the table above per fixture, and the SHA-256 of each file (`Get-FileHash`). Keep captures private: they contain addresses and hostnames of your lab.

## 7. Cleanup
Restore the VM to `clean-before-ioai`, delete `C:\IOAI-Test`, stop the CANARY listener, delete the temporary hosts-file entry.

## 8. This does not establish
That the whole product is offline. The full offline proof (installation, first launch, WebView2, all child processes, activation, updates) is `docs/testing/offline-clean-vm.md` (P1-14).
