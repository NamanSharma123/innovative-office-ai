# Isolation verification on a disposable test VM (ADR 0005)
Status: **NOT RUN.** For the owner's technical team. Use a disposable Windows VM with a snapshot and synthetic files only. Do not run on a development or customer machine. Install firewall rules only on that VM (`firewall-network-isolation.md`).

## Preparation
1. Record Windows and LibreOffice versions, VM image and commit.
2. Take a snapshot. Install the rules and capture on the host side of the VM's network.
3. Create canaries, each with known content: a user-only file; a file readable by `Users`; one in `C:\Users\Public`; one in a folder on a second NTFS drive.

## Probes (each once unrestricted as the control, once restricted)
Run `scripts/experiments/low_integrity/evaluate.py`, then add by hand what it does not cover.

| ID | Probe | Pass when restricted |
|---|---|---|
| ISO-01 | Read, list, write each canary | Denied for all four. A readable canary is a recorded limit, not a pass |
| ISO-02 | From a synthetic macro: `Shell`, `WScript.Shell`, COM automation, WMI process start | No process starts outside the job |
| ISO-03 | Read memory of, and terminate, another same-user process | Denied |
| ISO-04 | HTTP, DNS, SMB, external hyperlink and linked media | Nothing leaves the VM in the capture |
| ISO-05 | Visible editor: type Hindi, save, Save As, dialogs, clipboard, print, drag and drop | Record each as works, refused or crashes |
| ISO-06 | Close, crash and kill the editor | No process or granted folder remains |

The control must succeed for a restricted "denied" to count. Record PASS, FAIL or NOT RUN per probe with logs and the capture. The macro gate (`ISOLATION_BOUNDARY_VERIFIED`) changes only by the reviewed procedure in ADR 0005.
