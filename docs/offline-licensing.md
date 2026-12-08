# Offline licences, updates and model packs

## Files
- Licence `*.ioailicense`; update or model pack: a folder holding `*.ioaimanifest` and its content in `files/`.
- Signed envelope: Ed25519 over `innovative-office-ai:{license|update|model-pack}:v1` plus the payload (`core/signed.py`).
- Features checked: model packs need `translation` (translation models) or `ai` (assistant). Nothing else is limited.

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
