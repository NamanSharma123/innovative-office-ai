# ADR 0012 — Secure Locker vault

Status: implemented 2026-12-23; independent cryptography review NOT DONE.

## Context
The Secure Locker only locked one chosen file at a time (`core/locker.py`). The product contract (P5) asks for an
encrypted locker using established cryptography. The owner asked for a locker that holds files, lists them, gives them
back, locks itself and survives a restart.

## Decision
A vault folder `<data dir>\locker-vault` (`core/vault.py`, API `core/vault_views.py`):
- **Key:** scrypt (N=2^17, r=8, p=1, 16-byte salt) from the password gives a 32-byte master key. The password is never
  stored or logged; `vault.meta` holds the salt and an AES-GCM check value so a wrong password is recognised.
- **Per-item keys:** HKDF-SHA256 from the master key with a random 16-byte salt per item and a purpose label
  (`item` or `index`). Items use the existing chunked AES-256-GCM layout of `core/locker.py` (64 KiB chunks; counter
  and last-chunk flag in the nonce; header authenticated), so cut, reordered or altered files are refused.
- **Encrypted index:** names, sizes and a SHA-256 of each file are in one encrypted file. On disk there are random item
  names and sizes only. Export writes through `atomic_output` and publishes only if every chunk authenticates and the
  SHA-256 equals the recorded one; an existing file is never replaced.
- **State:** the unlocked key exists only in the application process. It locks after 1, 5 (default), 15 or 30
  minutes without use (status polling does not count as use), on "Lock now", and when the process ends.
- **Attempts:** five wrong passwords in a row make the next tries wait 30 s, 60 s, and so on (in addition to the
  scrypt cost of about 128 MiB and about a second per attempt). The counter is in memory: it resets on restart.
- No custom algorithm; only `cryptography` primitives. The API takes opaque item ids (32 hex characters) and a password;
  paths come only from the operating system's dialogs through the existing document grants.

## Trust boundaries and abuse cases (tests)
- Page to service: unknown fields, bad ids, missing confirmation on remove, bad idle values are refused (TEST-VLT-07).
- Stored files at rest: no readable content or names (TEST-VLT-01; installed check reads the folder).
- Wrong password, throttling, restart (TEST-VLT-02). Altered, cut or missing item, altered index or check (TEST-VLT-03,
  04). Idle lock (TEST-VLT-05). Logs hold no password or file name (TEST-VLT-07).

## Residual risks (not hidden)
- A forgotten password cannot be recovered. A weak password is only slowed by scrypt, not prevented (minimum 10 chars).
- Python cannot erase key bytes from memory with certainty; a memory dump of the running, unlocked application, or
  malware running as the same user, can read the key. The vault does not defend against that.
- The throttle resets when the application restarts; an attacker with the files can try passwords offline, limited by
  scrypt cost only.
- File names are encrypted but the number and approximate sizes of items are visible.
- Opening a stored document inside the application is deliberately not offered: it must go through the secure
  existing-file opening gate (ADR 0003), which is closed.
