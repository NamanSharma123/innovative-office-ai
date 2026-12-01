# Cross-user verification (R-071): can another Windows user reach the application?
Status: **NOT RUN with a second account.** The probe's self-test (run as the owner) reaches the private folders, pipes and process memory, which shows it detects access. That is not the result.

## You do these steps; no script creates accounts or handles passwords
1. In an **administrator** PowerShell, create a temporary standard user. Windows prompts for the password; do not put it on the command line.
   ```powershell
   $password = Read-Host -AsSecureString "Temporary password for OfficeAITest"
   New-LocalUser -Name OfficeAITest -Password $password -Description "Temporary test account"
   Add-LocalGroupMember -Group Users -Member OfficeAITest
   ```
   Do **not** add it to Administrators.
2. In your **normal** (not elevated) PowerShell, from the repository root:
   ```powershell
   .venv\Scripts\python.exe scripts\security\cross_user\prepare_owner.py
   ```
   It prints a `runas` command and waits.
3. In a **second** normal PowerShell window, run that `runas` command and type the OfficeAITest password. If the quoted form fails, sign in as OfficeAITest (Switch user) and run the shorter `powershell.exe ... probe_other_user.ps1` command shown inside it. `runas` needs the Secondary Logon service.
4. When the probe says it has finished, press Enter in the first window. It prints each check and `CROSS-USER RESULT: PASS` or `FAIL`, saves `reports\cross-user-OfficeAITest.json`, and deletes its shared folder.
5. Remove the account (administrator PowerShell): `Remove-LocalUser -Name OfficeAITest`. If you signed in as that user, also delete its profile in *System Properties → Advanced → User Profiles*.

## What is checked
The data folder is synthetic and under `C:\Users\Public`, so only the application's own access lists protect it (your real data under `%LOCALAPPDATA%` is also covered by your profile's permissions).

| Check | Required result |
|---|---|
| Controls: read a public file; open an open-to-all pipe for writing | allowed (otherwise the run is invalid) |
| List, read, write in `db`, `tmp`, `backups`, `logs`, `editor-profiles`; read the engine profile | denied |
| Open the UNO pipe or LibreOffice instance pipe for writing | denied |
| Local service without a token | status 401 |
| Read memory of the application process (holds the token) or the engine | denied |
| Read-only open of the UNO pipe; seeing the engine command line | recorded only (the pipe's access list allows read) |

The run is invalid if the probe runs as the owner or elevated. Not covered: remote SMB access to the pipes, administrators, and programs of the same user.
