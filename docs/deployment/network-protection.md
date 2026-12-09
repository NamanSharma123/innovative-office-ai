# Network protection for LibreOffice: deployment procedures
Status: **PREPARED, NOT RUN on any machine.** The owner approved installation and testing on an **isolated test VM only** (2026-12-02). Do not install on a development or production machine. Design and gaps: `docs/adr/0004-network-isolation.md`. Test procedure and evidence to collect: `docs/testing/firewall-network-isolation.md`. Nothing here proves zero external traffic; only a capture does.

The mechanism is one display group of program-specific Windows Firewall block rules (outbound and inbound) for every LibreOffice program. It changes no other program, port, profile or default policy. Script: `scripts/security/firewall/IoaiEngineFirewall.ps1` (exit codes: 0 success, 10 not elevated, 11 invalid folder, 12 verification failed, 13 `-Apply` missing, 14 a firewall command failed).

## 1. What the application does about it
| Situation | Application behaviour |
|---|---|
| Rules present, enabled, unrestricted, all programs covered, profiles on, policy allows local rules | `protected`: documents can be created and opened |
| No rules | `missing`: no document is created or opened; Settings and Home say why |
| A rule disabled, an allow rule, inbound only, restricted by address, port, protocol, interface, service or authentication, wrong program path, or a rule from Group Policy that is not local | `ineffective`: refused |
| Firewall profile off, or Group Policy ignores local rules | `ineffective`: refused |
| The firewall cannot be read, or the answer is damaged or unexpected | `unknown`: refused |
| Not Windows | `unsupported`: refused |
The check is repeated at the moment of every launch. It proves the rules and policy are in place. **It does not prove traffic is blocked** (a rule can exist and still not apply); the capture on the VM does.

## 2. Install (standalone installer, administrator once)
Since 2026-12-08 `<LibreOffice program folder>` is the product's own copy, `Program Files\Innovative Office AI\LibreOffice\program`, installed by `Install-Engine.ps1` from the engine package, which also adds the rules. There is no MSI yet; the points below describe what one must do.
1. A custom action of the MSI runs, elevated, after LibreOffice is present:
   `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<install>\tools\IoaiEngineFirewall.ps1" -Action Install -ProgramDir "<LibreOffice program folder>" -Apply`
2. Exit code 0 means the rules were created and their properties verified. Any other code fails the install step with the printed reason (the installer must show it and must not continue silently).
3. Daily use stays unelevated: the application only **reads** the rules.
4. If a user installs without administrator rights, the product reports `missing`, creates and opens nothing, and tells them to ask an administrator.
5. Verify from a standard user session: `... -Action Status -ProgramDir "<folder>"` exits 0; the application shows `protected` in Settings.

## 3. Silent deployment
Same command, from a deployment tool running as SYSTEM or an administrator, with the exit codes above as the result. `-Action Plan` (read-only) prints the 64 rules (32 programs, two directions, for the product's own copy) that Install would create. `-Action Status` is read-only and works without elevation.

## 4. Upgrade, repair and LibreOffice updates
- **Application upgrade:** run Install again. It creates the new rules first, then removes the old ones by name, and undoes its own changes if a command fails (exit 14). It is idempotent.
- **LibreOffice update to a different folder or with new programs:** the rules are path-based, so the application reports `ineffective` and refuses until Install is run for the new folder. The signed update procedure must include this step.
- **Repair:** Install again.

## 5. Rollback
`-Action Remove -ProgramDir "<folder>" -Apply` removes only the rules of the group `Innovative Office AI - engine network isolation` (exit 0). Result: `missing`; the product stops creating and opening documents, which is the safe direction. Restoring the VM snapshot taken before Install is the test rollback.

## 6. OEM and golden images
- The rules contain only program paths: no machine name, user, token, activation data or secret, so they are safe to clone.
- Install them in the golden image after LibreOffice, **before** generalization (sysprep); after cloning, `Status` must exit 0 without running anything. Test on a generalized image and on a cloned PC (NOT RUN).
- If the OEM bundles its own LibreOffice folder, pass that folder as `-ProgramDir`. A second copy elsewhere is not covered.

## 7. Uninstall
Run `-Action Remove -Apply` before or as part of removing the product. The uninstaller must leave **no** rule of the group (check with `Get-NetFirewallRule -DisplayGroup 'Innovative Office AI - engine network isolation'`; to be tested). It must not remove LibreOffice rules that other products or the user created.

## 8. Known limits (do not claim around them)
Loopback is not filtered by Windows Firewall; SMB (kernel) and the DNS Client service's lookups are not covered by program rules; WinHTTP auto-proxy lookups and a browser started by a clicked hyperlink are outside the rules; Group Policy can override local rules (the check reads the effective policy); a user with administrator rights can change the rules. The status check has never run against real installed rules.

## 9. Required approvals and evidence before any customer use
Owner approval for each machine class; the VM results of `docs/testing/firewall-network-isolation.md` with a capture and a clean baseline; the SMB and DNS decisions taken from that evidence; an independent review (R-101).
