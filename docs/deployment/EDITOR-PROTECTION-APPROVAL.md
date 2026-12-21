# Editor protection on the owner's laptop: approval request (2026-12-21)

Status: **APPROVED by the owner (Option B) and EXECUTED 2026-12-21 11:52** through the application's own button (one UAC prompt, accepted on the second attempt; the first was not accepted and changed nothing). 64 rules now present. Independent isolated acceptance remains PENDING. Results: `docs/progress.md` 2026-12-21 (2).

## Root cause of "Protection is not set up yet"
The product's own check reports `missing`: 0 of 32 LibreOffice programs have a block rule. Nothing else is wrong.
Read-only evidence: engine 26.8.3.1 present at `C:\Program Files\Innovative Office AI\LibreOffice` (13,787 files verified);
Windows Firewall service and all three profiles on; no third-party firewall registered in Security Center (McAfee is
registered as antivirus only; `mc-fw-host` is its framework host); `evaluate()` needs every program covered by an enabled
outbound block rule, all profiles, no other firewall product, no policy ignoring local rules (rules existing is not
enough). The firewall script run through the same ShellExecute route (20,443-character command, limit 32,767): `Status`
exit 12 (not protected), `Plan` exit 0 = 32 programs, 64 rules (`reports/firewall-plan-20261221.txt`).
Second finding: the app installed on 17 Dec contains an older firewall script (SHA-256 `0B6DB58D...`), not the
collaborator-hardened pinned one (`CB9571CF...`). Its button would have run the untested older script. Fixed by
installing the current build beside it: `D:\InnovativeOfficeAI_Data\installed-20261221` (the old folder is untouched).

## Proposed change (needs your separate approval)
- Action: in the new app, Writer > "Set up protection" (or `Setup.ps1 -Action Repair -Edition Core -Target ... -EditorProtection`).
  Windows shows one UAC prompt; the elevated PowerShell runs only the pinned script, `-Action Install -Apply`.
- Rules: 64 = 32 programs x (outbound BLOCK + inbound BLOCK), all profiles, all protocols (IPv4, IPv6, TCP, UDP), group
  "Innovative Office AI - engine network isolation". Programs: every .exe/.bin under
  `C:\Program Files\Innovative Office AI\LibreOffice\program` (listed in `reports/firewall-plan-20261221.txt`).
- Impact on other applications: none. Program-specific rules; no port, profile, default-policy, McAfee or Defender change.
  A LibreOffice installed elsewhere is not affected.
- Afterwards I run: the read-only product check (must say protected), IPv4/IPv6 connection probes to documentation
  addresses (192.0.2.1, 2001:db8::1; a block answers instantly, no packet leaves), then Writer/Sheets/Slides in the window.

## Rollback
- Undo the rules (admin PowerShell): `Remove-NetFirewallRule -DisplayGroup 'Innovative Office AI - engine network isolation'`
  or the app's remove action; verify: `(Get-NetFirewallRule -DisplayGroup 'Innovative Office AI - engine network isolation' -EA SilentlyContinue | measure).Count` = 0.
- Undo the app build: keep using the old folder `installed-20261217`, delete nothing; `installed-20261221` can be removed
  with its `Uninstall.ps1` (data is kept).

## Evidence and what is NOT proven
- Have: product check logic (unit-tested, strict), script Plan/Status results above, collaborator suite 362 passed / 55
  skipped (rules logic and hardening, no real enforcement), installed build check (PDF, OCR, translation, window).
- NOT RUN anywhere: `Run-FirewallAcceptance.ps1` (real IPv4/IPv6/child-process enforcement, DNS, SMB records, McAfee
  interplay, repair/removal on a clean machine). The disposable Windows lab does not exist (this laptop is Windows 11 Home:
  no Hyper-V or Sandbox). Package for the collaborator: `D:\InnovativeOfficeAI_Data\collaborator-firewall-package-7a388f8`.
- Known limits (ADR 0004): loopback is not filtered (the app's own traffic works); a program rule does not stop SMB sent by
  the kernel or lookups made by the DNS Client service; a new LibreOffice path needs the rules again; a per-user install
  can be changed by that user (unsigned alpha); linked-resource behaviour is judged only by the collaborator canary test.
