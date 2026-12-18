# Editor engine installation: consolidated approval package (2026-12-18)

Status: PREPARED, NOT RUN. Nothing below has been executed with administrator rights. Needs the owner's explicit approval.

## Diagnosis of the installed application (evidence, read-only)
- Running program: `D:\InnovativeOfficeAI_Data\installed-20261217\app\InnovativeOfficeAI.exe` (the latest build, 0.1.0-alpha, built from fa46c6c).
- Cause of "The editor component is not installed": the product looks only in `C:\Program Files\Innovative Office AI\LibreOffice`
  (read from the machine registry, never from a user-changeable variable). That folder does not exist, so the product is
  correct to refuse. The engine package was never installed there on this computer (installing needs an administrator).
  The development-mode tests pass because they use a test-only engine and replace the network gate; the installed
  application does not. This is not a detection bug and the check is not weakened.
- "AI add-on not installed": the add-on files must be inside the installed copy (`app\_internal\assistant-models-lite`,
  `assistant-models`). The add-on packs exist (`build\alpha\*.zip`) but were never installed into `installed-20261217`.
  This needs no administrator, but the application must be closed first.
- Recent documents are empty because no document has ever been saved from this installed copy (the editor never opened).

## What will be installed (verified without administrator rights)
| Item | Value |
|---|---|
| Package folder | `D:\InnovativeOfficeAI_Data\pkg-engine-20261214` (zip `build\alpha\InnovativeOfficeAI-engine-26.8.3-win64.zip`) |
| Engine | LibreOffice 26.8.3 (MPL 2.0 and others), unmodified except pip/setuptools stubs removed; notice in `NOTICE-ENGINE.txt` |
| Zip SHA-256 | `1be236083e1b10b7b47907177d0696f453aae35223f8359ac3403be46d3b07e4` (matches the recorded build) |
| Install-Engine.ps1 SHA-256 | `B2485E9C60340A3FFFFC63134991B047CD6DD1BBEABBC5D334FAA751C1606E7F` |
| IoaiEngineFirewall.ps1 SHA-256 | `A0A7E3B7CDEBDBA216AC7328CA63164FEF8D25297125A8D0610174289B96781C` (SUPERSEDED 2026-12-18 by the Windows collaborator change: current `CB9571CF7C2B8F02C573D9D6AAE3F056F9F53DBBD1D61AA9D7E9FC38FA4E6891`) (pinned in Install-Engine.ps1; includes team fix cdbb971) |
| Contents check | all 13,787 files hashed against SHA256SUMS.txt: 0 mismatches, 0 unlisted files |
| Size | about 698 MB; C: has 26 GB free |

## Exact commands (run in an administrator PowerShell)
```powershell
# 1. Read-only: confirm what is there now (no change)
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\InnovativeOfficeAI_Data\pkg-engine-20261214\Install-Engine.ps1" -Action Status
# 2. Install the engine and its firewall rules
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\InnovativeOfficeAI_Data\pkg-engine-20261214\Install-Engine.ps1" -Action Install -LogFile "D:\InnovativeOfficeAI_Data\install-engine-20261218.log"
# 3. Read-only: verify
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\InnovativeOfficeAI_Data\pkg-engine-20261214\Install-Engine.ps1" -Action Status
```
Why an administrator: writing under Program Files (so a standard user or malware cannot swap engine files) and creating firewall rules.

## What changes on the computer
- Creates `C:\Program Files\Innovative Office AI\` containing `LibreOffice\` (copy, checksum-verified before it replaces anything) and a checked copy of `IoaiEngineFirewall.ps1`.
- Windows Firewall: 64 rules (outbound BLOCK and inbound BLOCK, all profiles, one pair per engine .exe/.bin, 32 programs),
  all in the group "Innovative Office AI - engine network isolation", each naming only a program under the product's folder.
  No port rules, no default-policy or profile change, no other program affected. Windows Firewall, Defender and UAC stay on.
  Chrome, Edge, VS Code, Git, Claude Code, Windows Update and VPN are not matched by any rule.
- Not touched: any LibreOffice or Microsoft Office you installed, the registry (read only), pagefile, services, user data.
- Known limit (ADR 0004): program rules do not filter loopback, SMB sent by the kernel, or the DNS Client service. The
  mandatory isolated-VM acceptance for those is NOT RUN (this computer is Windows 11 Home: no Hyper-V or Sandbox).
  Installing on the primary computer before that acceptance is the owner's decision; customer-file opening stays gated.

## Rollback
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\InnovativeOfficeAI_Data\pkg-engine-20261214\Install-Engine.ps1" -Action Remove
```
Removes only the product's firewall group, then the engine folder. Verify: `Get-NetFirewallRule -Group 'Innovative Office AI*'` returns nothing and `C:\Program Files\Innovative Office AI` is gone.

## After approval
Application detection, then installed-window acceptance (create/save/reopen in Writer, Sheets, Slides, Recent Documents) run against `installed-20261217`.
