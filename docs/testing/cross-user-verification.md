# Cross-user security test (R-071): can a second Windows user reach the application?
For: the technical team. Status: **NOT RUN.** It stays NOT RUN until the evidence folder described below is returned and reviewed. A self-test is not a result.

The scripts create no account, handle no password and change no system permission. Account creation and removal are manual steps for a person with administrator rights on a **test machine**. Do not use a machine or account that holds real or confidential documents.

## 1. Test machine and prerequisites
| Item | Requirement |
|---|---|
| OS | Windows 11 x64. Record edition and build. Use a VM or a spare test PC |
| LibreOffice | **26.8.3** exactly, installed for all users in `Program Files`. Other versions are refused |
| Source | The commit named in your test request, in user A's own profile folder (for example `C:\Users\OwnerA\ioai`). Not under `C:\Users\Public` or another shared folder |
| Python environment | `.venv` set up as in `README.md` from the hash-locked files in `requirements/`. Nothing else installed |
| Secondary Logon service | needed only if you use `runas` |

## 2. Accounts (manual, administrator)
Two **local standard users**: `OwnerA` (runs the application) and `SecondB` (the attacker). Neither may be in Administrators. Create them in *Settings → Accounts → Other users*, or in an **administrator** PowerShell; Windows prompts for each password. Never put a password on a command line, in a file or in the evidence.

```powershell
foreach ($name in 'OwnerA', 'SecondB') {
    $password = Read-Host -AsSecureString "Temporary password for $name"
    New-LocalUser -Name $name -Password $password -Description "Temporary test account"
    Add-LocalGroupMember -Group Users -Member $name
}
Get-LocalGroupMember -Group Administrators   # neither name may appear
```
Sign in once as each account so that Windows creates its profile.

## 3. Run
1. Sign in as **OwnerA**. In a normal (not elevated) PowerShell, from the source folder, first run the self-test:
   ```powershell
   .venv\Scripts\python.exe scripts\security\cross_user\prepare_owner.py --self-test
   ```
   It must end with `NOT RUN - SELF-TEST OK`. That shows every "must be denied" check can detect access. If it says `SELF-TEST INCOMPLETE`, stop and report it.
2. Start the application once (`.venv\Scripts\python.exe -m ioai_launcher`, following `README.md`) and close it, so that OwnerA's real application data folder exists.
3. Run:
   ```powershell
   .venv\Scripts\python.exe scripts\security\cross_user\prepare_owner.py
   ```
   A LibreOffice window with a synthetic document opens. Leave it open. The script prints the probe command and waits.
4. As **SecondB**, run that command, either after *Switch user* (do not sign OwnerA out) or through the printed `runas` line.
5. When the probe says it has finished, return to OwnerA's window and press Enter. The script closes the engine and editor, removes its shared folder and writes the evidence.

## 4. What is checked
The data folder is synthetic and sits under `C:\Users\Public`, so only the application's own access lists protect it.

| Area | Checks | Required |
|---|---|---|
| Controls | read a public file; open an open-to-all pipe for writing | allowed (otherwise INVALID) |
| Application storage | list, read, write in `db`, `tmp`, `backups`, `logs`, `editor-profiles` | denied |
| Real application data | list OwnerA's profile folder and application data folder (names only) | denied |
| Private engine and editor profiles | read the engine settings; list and write the editor profile | denied |
| Temporary documents | read and change the synthetic work-in-progress document | denied |
| Control channels | UNO pipe and both LibreOffice instance pipes: open for write, and read-write | denied |
| | the same pipes read-only; seeing the engine command line | recorded only. Read is allowed by the measured access list (R-H). Pipe names are not secrets |
| Token | local service without a token and with a wrong token | status 401 |
| | open the application, engine and editor processes to read or write memory, create a thread, duplicate handles, query or terminate | denied |
| Token (owner side, automatic) | the real launch token is in no file of the data folder and in no process command line | none found |

## 5. Pass and fail
The script prints one line starting `CROSS-USER RESULT:`.

| Result | Meaning | Action |
|---|---|---|
| `PASS` | controls allowed, both accounts non-elevated standard users and different, targets alive at the end, every required check as required, no token leak | send the evidence |
| `FAIL` | any required check differs, **including an `error:` result**, or a token leak | send the evidence; do not retry until it passes |
| `INVALID` | the run proves nothing (reason printed) | fix the setup and rerun; send both runs |
| `NOT RUN` | prerequisites, pipes or results missing | report why |

An `error:` result is not a denial. Do not edit results or scripts to change an outcome. If you change a script to make it run, send the change with the evidence.

## 6. Evidence to return
1. The whole folder `reports\cross-user\<time>-second-user\`: `summary.txt`, `probe-results.json`, `owner-side.json`, `SHA256SUMS.txt`. Also the self-test folder.
2. Output of `whoami /groups` run in each account, and of `Get-LocalGroupMember -Group Administrators`.
3. `winver` build number, tester name and date, and which method was used (Switch user or runas).

The files contain account names, SIDs, the computer name and synthetic paths. They contain no password or token. Send them only through the team's private channel. `reports/` is not committed to Git.

## 7. Cleanup
1. Check that no `C:\Users\Public\ioai-xuser-*` folder remains. If the run was interrupted, close LibreOffice and delete only folders with that prefix.
2. Check in Task Manager that no `soffice` process remains for either account.
3. Remove the accounts (administrator): `Remove-LocalUser -Name OwnerA`, then `Remove-LocalUser -Name SecondB`. Delete their profiles in *System Properties → Advanced → User Profiles*. On a VM, restoring the snapshot is enough.

## 8. Not covered by this test
Access to the pipes from another computer over SMB; administrators and SYSTEM; programs running as the same user; fast user switching timing attacks, such as creating a pipe name before the owner does; Terminal Server with many users; a user-chosen document folder that is itself shared (saved documents get that folder's permissions).
