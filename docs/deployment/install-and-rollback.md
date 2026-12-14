# Install, launch and roll back (unsigned internal alpha)

Built locally; nothing here is signed or published. Package file names are under `build\alpha\` (git-ignored). Record
the SHA-256 of the files you actually install (`Get-FileHash <zip>`).

## 1. Build and check the packages (no administrator)

```powershell
.venv-packaging\Scripts\python.exe scripts\packaging\build_alpha.py
.venv\Scripts\python.exe scripts\packaging\verify_alpha.py build\alpha\InnovativeOfficeAI-0.1.0-alpha-win64.zip
.venv\Scripts\python.exe scripts\packaging\build_engine_pack.py
```

## 2. Install the application (current user, no administrator)

Unzip the application zip, then in that folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -Target D:\InnovativeOfficeAI_Data\installed -NoShortcut
```

- Writes only the target folder (and a Start menu shortcut unless `-NoShortcut`). No registry, service or association.
- Upgrade: add `-Upgrade`; the previous copy is restored if anything fails.
- Launch: `D:\InnovativeOfficeAI_Data\installed\app\InnovativeOfficeAI.exe`
- Data folder: set `IOAI_DATA_DIR` before launch to keep test data apart from real data.
- Roll back: `D:\InnovativeOfficeAI_Data\installed\Uninstall.ps1` removes only the packaged files. Documents and the data
  folder stay.

## 3. Editor component (administrator; needs the owner's approval on the development computer)

Without it, Writer, Sheets and Slides report that the editor component is not installed. Unzip the engine pack, then from
an **administrator** PowerShell in that folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-Engine.ps1 -Action Install -LogFile C:\Temp\ioai-engine.log
```

| Changes | Where |
|---|---|
| A private copy of LibreOffice | `C:\Program Files\Innovative Office AI\LibreOffice\` |
| Outbound and inbound block rules for every program in that copy | Windows Firewall group `Innovative Office AI - engine network isolation` |

Not changed: an existing LibreOffice or Microsoft Office, user documents, other firewall rules, Defender, UAC, registry
associations.

- Check without administrator: `.\Install-Engine.ps1 -Action Status`
- Roll back (administrator): `.\Install-Engine.ps1 -Action Remove` removes the rules first; if they cannot be removed,
  nothing else is changed. Then it deletes the private copy.
- Exit codes: 0 success, 1 failure, 3 files installed but rules not (the application then refuses to start the editor),
  10 not an administrator.

A copy without rules for package testing, without administrator: `-Root <test folder> -NoFirewall`. The application does
not use such a copy.

## 4. Not covered by installing

Firewall effectiveness (packet capture, DNS, SMB, IPv4 and IPv6), standard-user and clean-machine behaviour: see
`docs/testing/collaborator-vm-package.md`. Opening customer files stays off until that acceptance passes.
