# Innovative Office AI: firewall acceptance, step by step

For a team member. You do not need the source code. Time: about 1.5 hours. Use **only a disposable Windows 11 x64
computer or VM** (restore a snapshot afterwards) and a second machine, CANARY, on the same **isolated** network (no route
to the Internet or to the office network). No personal files, no work or Microsoft sign-in. Do not turn off Windows
Firewall, Defender or UAC at any point. Do not run any of this on the owner's laptop or on a computer you work on.

## What this proves
The product ships its own copy of LibreOffice. Windows Firewall rules (64: block in and out for each of its 32 programs)
must stop it using the network, while other programs and the product's own local traffic keep working.
Result of this test = **ACCEPTED** only if every PASS/FAIL line is PASS and every RECORD/NOT RUN line is filled in below.

## Files you were given (check them first)
`SHA256SUMS.txt` lists every file. In PowerShell: `Get-FileHash <file>` and compare. If one differs, stop and tell the sender.

## Step 1: CANARY (second machine, administrator PowerShell)
```
powershell -ExecutionPolicy Bypass -File Start-Canary.ps1 -Log C:\canary\canary.log
```
Leave it running. Note CANARY's **IPv4** address (and **IPv6**, if the lab has one: `ipconfig`). Optional but wanted:
a lab DNS name that exists **only** in the lab DNS (not in a hosts file), and an SMB share on CANARY.

## Step 2: test computer (administrator PowerShell)
1. Preflight (changes nothing): `powershell -ExecutionPolicy Bypass -File Test-VmReadiness.ps1 -Report C:\IOAI-Evidence` .
   It must say **READY**. If it says NOT READY, fix what it lists or use another computer.
2. Take a snapshot called `before-ioai`.
3. Unzip `InnovativeOfficeAI-engine-26.8.3-win64.zip` into `C:\IOAI-pkg\engine` (so that `C:\IOAI-pkg\engine\Install-Engine.ps1` exists).
4. Run (replace the addresses; leave out the optional parts you do not have):
```
powershell -ExecutionPolicy Bypass -File Run-FirewallAcceptance.ps1 -Package C:\IOAI-pkg\engine -TestHost <CANARY IPv4> -TestHostV6 <CANARY IPv6> -DnsName <lab-only name> -SmbShare \\<CANARY>\share -Report C:\IOAI-Evidence\firewall -IUnderstandThisIsATestComputer
```
It takes 10 to 20 minutes (it copies and checks 13,787 files twice). It prints `PASS`, `FAIL`, `RECORD` or `NOT RUN` for each
check and ends with a summary. If an early line says the lab does not work, nothing was changed beyond the engine files:
fix the lab (CANARY unreachable, or the control connection fails) and run again.

## Step 3: checks the script cannot do (fill in the sheet below)
- **F1 (on CANARY)**: open `C:\canary\canary.log`. Search for `ioai-soffice-probe`. **Expected: no line.** Any line = FAIL.
  Also confirm lines with `control from` exist for the test computer (the lab worked).
- **I3 (test computer, while protected)**: the script removes the rules when it ends, so do this by hand:
  `Install-Engine.ps1 -Action Install` from `C:\IOAI-pkg\engine` (administrator),
  then use Edge or Chrome, `git ls-remote https://github.com/git/git` (if allowed in your lab), and Windows Update's
  "Check for updates" if the lab has Internet access for that; record whether each still works exactly as before. Then
  remove again: `Install-Engine.ps1 -Action Remove`. In an isolated lab with no Internet, record "no Internet in lab"; the curl
  checks I1/I2 are then the evidence.
- **Third-party security software (check C3 and this)**: if the lab image has a third-party firewall or antivirus, install it
  *before* the run and repeat Step 2. A third-party firewall that registers with Windows Security can switch Windows
  Firewall rules off: then the product must say "protection ineffective" (see the application's Writer screen) and C2 may
  FAIL: that is the correct, safe result; write it down. Never add an exclusion for the product's folder.
- **DNS and SMB (G1, G2)**: the script only RECORDs them. Look at the DNS server log and CANARY's SMB log: write down whether
  the engine's lookup / share access appeared. This is a known limit of program-based rules; the owner decides.

## Step 4: the application (only if every PASS/FAIL line above is PASS)
Unzip `InnovativeOfficeAI-0.1.0-alpha-win64.zip`, run `Install.ps1` (standard user), install the engine with rules
(`Install-Engine.ps1 -Action Install`, administrator). Start the application, open **Writer**: it must offer to create a
document and open the editor inside the application window (no separate LibreOffice window). Type a few English and Hindi
words, press Ctrl+S, save as `test.docx`, close, reopen from Recent. Repeat for Sheets (a formula `=SUM(A1:A3)`) and Slides.
Record the results below with a screenshot. Then **repair**: delete one rule (`Get-NetFirewallRule -DisplayGroup 'Innovative Office AI*' | select -First 1 | Remove-NetFirewallRule`),
open Writer: it must say protection needs repair; use **Repair protection**. Then **Remove protection** and uninstall.

## Step 5: rollback (always, even after a failure)
```
powershell -ExecutionPolicy Bypass -File C:\IOAI-pkg\engine\Install-Engine.ps1 -Action Remove
```
then restore the snapshot `before-ioai`. Check: `Get-NetFirewallRule -DisplayGroup 'Innovative Office AI*'` shows nothing and
`C:\Program Files\Innovative Office AI` does not exist.

## Send back
The whole `C:\IOAI-Evidence` folder (results.txt, capture.txt, installer.log, readiness files), CANARY's `canary.log`,
screenshots from Step 4, and this sheet, privately (they contain computer names). Do not post them publicly.

## Result sheet
| Check | Result (PASS / FAIL / what you saw) |
|---|---|
| Preflight READY | |
| results.txt summary line | |
| Any FAIL lines (paste) | |
| F1 canary.log has no `ioai-soffice-probe` | |
| I3 other programs unaffected | |
| C3 security software present (names) | |
| G1 DNS: lookup seen by lab DNS? | |
| G2 SMB: share access seen? | |
| Step 4 Writer create/type Hindi/save/reopen | |
| Step 4 Sheets formula/save/reopen | |
| Step 4 Slides create/save/reopen | |
| Step 4 repair and remove protection | |
| Rollback done, snapshot restored | |
| Tester, date, Windows build | |
