# Offline licences, updates and model packs

## Files
- Licence `*.ioailicense`; update or model pack: a folder holding `*.ioaimanifest` and its content in `files/`.
- Signed envelope: Ed25519 over `innovative-office-ai:{license|update|model-pack}:v1` plus the payload (`core/signed.py`).
- Features are checked as described under Editions.

## Editions (owner decision D4, 2026-12-08)
The **signed `features` list decides**; the table in `core/editions.py` is only the starting policy used when
licences are issued, so a licence can grant more or less without a new build.

| Edition | Features |
|---|---|
| standard | `office`, `templates`, `pdf_basic` (merge, split, pages, rotate), `ocr_basic` (pictures, text output) |
| professional | standard + `pdf_advanced`, `ocr_advanced`, `ai`, `translation`, `locker`, `macros` |
| enterprise (OEM) | professional + `deployment`, `oem`, `policies`, `licence_admin` |
| evaluation | the same as enterprise, issued with test keys |

- **A build without a trusted key is an internal evaluation build and limits nothing.** Every build today is one.
- Never limited, with or without a licence and after expiry: existing documents, recovery data, unlocking locker
  files, security setup and repair, updates and licence import. Security protections are the same in every edition.
- `deployment`, `oem`, `policies` and `licence_admin` are names only: no feature behind them is enforced or built
  beyond the script installer's silent options and OEM defaults.

## Trusted public keys
The application reads `trusted-keys.json` (`{"key-id": "<base64 of the 32-byte public key>"}`) from its own bundled
folder (`app\_internal`) in a packaged build only. **No build contains this file today**, so every import is refused.
It protects only as well as the program folder is protected: with a per-user install, the user can replace it.

## Production provisioning (to be done by the company, not on a development machine)
1. On an offline, company-controlled computer or hardware token, generate an Ed25519 key pair with a key id that
   names the year and purpose. The private key never leaves that custody and is never copied into this repository.
2. Export only the public key, in PEM form (`-----BEGIN PUBLIC KEY-----`), into a file `{"key-id": "<PEM>"}` and build
   with `build_alpha.py --trusted-keys <file>`. The build refuses anything that is not a PEM Ed25519 public key.
3. Sign licences with the customer's installation ID (shown in Settings).

## Rotation and revocation
Ship a release whose `trusted-keys.json` holds the old and new public keys; sign with the new one; remove the old key
in a later release. A compromised key is removed immediately, and licences signed with it must be issued again.
There is no online revocation.

## Limits
Clock and rollback checks use values stored on the customer's computer. An update is a signed package holding one file, the release zip. The installed program verifies it again, unpacks it
and installs it after being closed, using the installer of the current copy; an elevated program refuses. The unpacked
files are not protected by the signature while they wait. Running `Install.ps1 -Upgrade` by hand installs whatever
version the user chooses, older ones included.
Model packs are verified and stored; no inference engine is included.

## Updates on a Mac (`core/mac_update.py`)

- The signed manifest may hold `notes`: plain text, at most 4000 characters. Settings show the version, the size and the notes before anything is installed, on every system.
- The package is one zip, made with `ditto -c -k --keepParent`, holding the `.app`. It must have the same bundle identifier, the version of the manifest, a whole seal and no link that leads out of it.
- The coming version is started once without a window and with an empty profile before the application is closed, and once more in its final place. If it does not start, nothing is changed, or the version before it is put back.
- The replaced version is kept in `offline/previous` of the data folder, one at a time, about 1.1 GB. Settings offer to go back to it. If the newer version converted the database, the copy from before the conversion is used and the newer one is kept in `database-of-newer-version-<time>`; tasks listed since then are then not shown.
- An application that runs from the disk image, or in a folder this person may not change, cannot be replaced.
