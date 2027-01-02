# Administrator manual

For version 0.1.0, an unsigned internal development version. See the [installation guide](INSTALLATION-GUIDE.md) for the steps on each system.

## What runs on the computer

One application for the signed-in user. It starts a small service that listens only on this computer (127.0.0.1) and accepts only its own window. There is no server to run, no account and no telemetry. Files from people are read by separate, restricted processes without network access: AppContainer on Windows, Landlock and seccomp on Ubuntu, the system sandbox on a Mac.

If such a process cannot be closed in on a computer, the tools that need it stay switched off. This is intended; there is no setting to skip it.

## Installing without questions

Windows (**not yet tried on Windows**):

```text
InnovativeOfficeAI-Setup.exe --quiet --log C:\Temp\ioai-setup.log
```

| Option | Effect |
|---|---|
| `--quiet` | No questions and no message boxes |
| `--target FOLDER` | Another program folder, given as a whole path |
| `--desktop-shortcut` | Also a shortcut on the desktop |
| `--log FILE` | Appends what happened to this file |

Exit codes: 0 done, 1 failed, 2 cancelled or wrong use. The setup refuses a changed package, an older version than the installed one, and a computer without enough space. It installs for one Windows account.

Ubuntu: `sudo sh Install.sh` asks nothing and ends with 0 on success. It installs for everyone on the computer; each account has its own data.

## Default settings

On Windows, the package's `Install.ps1` takes `-Provision defaults.json`. The file may hold `theme` (system, light or dark), `retention_hours` (1 to 720) and `low_disk_gb` (1 to 100). A person's own choice replaces these defaults.

## Licences and updates

Licences, updates and model packs are signed files brought on local media. **This build trusts no signing key, so it accepts none of them**, and nothing in it is limited by a licence. Opening your documents, recovery and unlocking files never depend on one.

When a build with a key accepts an update, Settings show its version, size and notes before it is installed. On a Mac the replaced version is kept, and Settings offer to go back to it. Documents and settings stay both ways.

To upgrade today, install the newer package. Before it changes its database, the application keeps a copy named `before-migration-…` in the data folder's `db` folder. It refuses a database written by a newer version and leaves it unchanged.

## Backup

Close the application and copy the whole data folder (see the installation guide). On a Mac the recovery copies need a key from that person's Keychain, and on Windows from that person's Windows account, so they do not open on another computer. **On Ubuntu that key is a private file inside the data folder**, so anyone who gets a copy of the whole folder can open the recovery copies: store such a backup safely. The locker opens with its password.

## Limits to tell people about

- Opening Office files from elsewhere is off until its security review is finished, and macros never run.
- Windows, Ubuntu and Mac packages are not signed. No outside security test has been done.
- Keep the operating system's protection on. If it blocks the application, do not add exceptions without approval.
