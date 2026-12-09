# Collaborator test package: VM, firewall, offline and AI acceptance

Status: **procedure ready; nothing in it has been run on a VM.** It exists because the development computer (Windows 11
Home, 7.7 GB, about 1 GB free in normal use, no Windows installation media, no hypervisor in working order) cannot host the
tests. The owner approved the VM firewall test (D1) and the use of a higher-memory collaborator computer. Nothing here is
to be run on the owner's own computer.

Rules for the tester: use only a disposable Windows 11 x64 VM or a reinstallable test computer; no personal files, no
Microsoft or work account, no real documents (synthetic fixtures only); an isolated network with no route to the Internet
or to a company network; never disable Windows Defender, the firewall or UAC; do not change anything on the host.

## 1. What to bring
| Item | Requirement |
|---|---|
| Host computer | 16 GB RAM or more (32 GB preferred), 8 or more cores, 150 GB free disk, a hypervisor already working (Hyper-V, VMware Workstation or VirtualBox). Nothing here installs one, changes BIOS settings or reboots the host |
| Windows media | A Windows 11 x64 installation ISO (an evaluation ISO from Microsoft is fine) and a licence or evaluation period. **Not supplied by this project** |
| VM sizing | 4 or more vCPU, 12 GB RAM (16 GB for the Standard AI checks), 80 GB disk, UEFI + virtual TPM (Windows 11 requirement), two virtual switches: **lab** (isolated, no route out) and none other. Snapshot names: `clean-before-ioai`, `ready-to-capture` |
| CANARY | A second machine or VM on the same isolated switch, fixed address, with a logging HTTP listener on 8080 and the name `canary.lab.test` in the VM's hosts file (details: `external-content-capture.md` section 1) |
| Files (from the developer, with SHA-256 in `reports/lite-build-20261209.log`) | `InnovativeOfficeAI-0.1.0-alpha-win64.zip`, `InnovativeOfficeAI-engine-26.8.3-win64.zip` (the product's LibreOffice), `InnovativeOfficeAI-assistant-qwen3.5-2b.zip`, `InnovativeOfficeAI-assistant-lite-qwen3.5-0.8b.zip`, `InnovativeOfficeAI-translation-en-hi.zip`; the repository folders `scripts\` and `docs\testing\` |
| Fixtures | Generated inside the VM: `scripts\security\external_content\make_fixtures.py` (20 synthetic files with a `MANIFEST.txt`) |

## 2. Prepare the VM
1. Install Windows 11 from the ISO with no network. Create a normal local user and an administrator account for the test.
2. Do **not** install LibreOffice, a browser sign-in, or anything else. Apply Windows updates before isolating, or not at
   all, and record the build. Connect only to the lab switch.
3. Copy the files in section 1 in on removable media or a one-way shared folder. Check each SHA-256 (`Get-FileHash`).
4. From an **administrator** PowerShell run the read-only preflight and keep its output:
   `powershell -ExecutionPolicy Bypass -File scripts\qa\vm\Test-VmReadiness.ps1 -Report C:\IOAI-Evidence`
   It changes nothing and prints READY or NOT READY with every reason. **Do not continue if it says NOT READY.** (On the
   owner's development computer it correctly says NOT READY: not a VM, 7.7 GB, 10.5 GB free, not an administrator,
   a default route, a LibreOffice installed.)
5. Take the snapshot `clean-before-ioai`.

## 3. The acceptance run (in order; each step has its own document)
| Step | What | Procedure | Pass rule |
|---|---|---|---|
| A | Firewall rules, program by program | `firewall-network-isolation.md` and `scripts\security\firewall\Test-EditorProtection.ps1 -Package <engine pack> -TestHost <CANARY> -Report C:\IOAI-Evidence\firewall -IUnderstandThisIsATestComputer` | `results.txt`: every line PASS except the two NOT RUN lines that a person judges from the capture and the CANARY log |
| B | Linked and external content, 20 fixtures, positive control first | `external-content-capture.md` sections 2-5 | Controls show traffic; protected runs show none from any process. `pptx-media` and `odp-media` are expected to FAIL (known: Media Foundation) |
| C | Offline clean install, first launch, 10 minutes idle, shutdown | `offline-clean-vm.md` | Both controls seen; no DNS, TCP or UDP flow to any non-loopback address from any product process |
| D | Isolation of the editor and other users | `cross-user-verification.md`, `isolation-verification.md` | As written there |
| E | AI add-ons on this VM | `docs\collaborator-ai-acceptance.md` | PASS, FAIL or NOT RUN per line |
| F | Installed-application check | `scripts\qa\installed_app_check.ps1 -Exe <installed>\app\InnovativeOfficeAI.exe -Work <empty folder>` | Each check PASS/FAIL/NOT RUN in its output |

Packet capture (all steps): primary on the virtual switch or the CANARY side; secondary inside the VM, as an
administrator: `pktmon start --capture --pkt-size 0 --file-name C:\IOAI-Evidence\guest.etl`, later `pktmon stop` and
`pktmon etl2pcap C:\IOAI-Evidence\guest.etl`. Take `Get-NetTCPConnection | Select OwningProcess,RemoteAddress,State` snapshots
during each step and name the owning process. A capture without a positive control proves nothing.

## 4. Expected results (what the developers expect; a difference is itself a finding)
- Step A: rules installed, status "protected"; every LibreOffice program blocked while an ordinary program still connects;
  a deleted rule is noticed and repaired; removal leaves no rule and no other rule changed.
- Step B: with the hardened profile no request for images, linked sheets, external references, `WEBSERVICE`, UNC or WebDAV
  targets; linked video in PPTX/ODP **does** request (needs the firewall from step A to stop it).
- Step C: nothing leaves the VM; the application, WebView2 and `soffice.bin` stay on loopback.
- Step D: the visible editor still runs without the restricted token (ADR 0005 addendum 2026-12-09): record that as it is.
- Step E: see the AI document; the real-inference lines that were NOT RUN on the development computer are run here.

## 5. If something fails or goes wrong
- A step that fails is recorded as FAIL with its evidence; do not retry until it passes. Restore `clean-before-ioai` and
  repeat once to confirm it is reproducible; record both.
- The firewall script removes its own rules (`-Action Remove` in `Set-EditorProtection.ps1`; `Test-EditorProtection.ps1`
  does it at the end). If a run is interrupted, restore the snapshot instead of repairing by hand.
- Stop at once, and tell the developers, if anything outside the VM is affected (host network, other machines).

## 6. Evidence checklist (return one folder or zip, keep it private: captures contain addresses and names)
- [ ] `readiness.json`/`readiness.txt` from section 2
- [ ] build numbers: Windows, LibreOffice 26.8.3, product version and commit, SHA-256 of every file used
- [ ] VM configuration (CPU, RAM, disk, switches), snapshot names, tester, dates (UTC)
- [ ] step A: `results.txt`, capture, rule listing before and after
- [ ] step B: per-fixture table (PASS/FAIL), switch-side and guest captures, CANARY log, the positive-control captures
- [ ] step C: the guest and switch captures for the whole run, DNS log, firewall log, process list
- [ ] step D: the outputs required by its document
- [ ] step E and F: outputs and screenshots; peak memory per AI run
- [ ] a list of anything unexpected, including OS-owned traffic (time sync, update, telemetry) listed separately

## 7. Verification list to complete inside the VM (PASS / FAIL / NOT RUN, with evidence file)
1. Rules present and scoped to the product's LibreOffice programs only.
2. Ordinary program connects; each LibreOffice program is blocked (positive and negative).
3. Linked-content fixtures: protected run silent, permissive run noisy.
4. Installer, first launch and idle: no external connection.
5. Application window opens; Writer, Sheets and Slides documents are created, saved, reopened (by a person).
6. The status shown by the application ("protected") matches the rules actually present (delete one: status changes).
7. Uninstall removes the rules and the files; other firewall rules unchanged.
8. AI: both add-ons install, answer offline, stream, stop, release memory.

This package does not establish that the product is safe, that Microsoft Office files are fully compatible, or that
the visible editor is isolated: that last item is an open blocker (ADR 0005).
