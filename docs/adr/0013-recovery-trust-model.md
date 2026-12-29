# ADR 0013 — Recovery trust model

Status: implemented 2026-12-29 (code and tests); independent security review NOT DONE; installed-window kill-and-recover
acceptance see `docs/progress.md`.

## Context
Autosave keeps a snapshot of each document that has unsaved work, in a private folder. After a crash the next run offers
the snapshots of sessions that ended. Until now a snapshot was believed if its `meta.json` named a file with a matching
size and SHA-256 — but the digest sat beside the file, so anyone able to write the folder could change both. The owner
policy (2026-12-28): restore only through a protected workflow that checks integrity, authorised provenance, private
storage and content validation; provenance supports validation and never replaces it; tampered, unknown-origin or invalid
snapshots are untrusted; originals are never overwritten; where protection cannot be established the path stays gated.

## Decision
1. **Seal.** `meta.json` (version 2) carries `seal`: HMAC-SHA256 over the owner folder name, the document folder name,
   `file`, `sha256`, `size`, `title`, `origin`, `source_name`, `saved_at`. Binding the place means a valid folder copied
   elsewhere is untrusted. The key is 32 random bytes kept in `<store>\seal.key` under Windows data protection (DPAPI,
   its own purpose string, so the assistant-history purpose cannot open it). Only this Windows account on this computer
   can recover it.
2. **Offer.** `recoverable()` lists only snapshots whose seal verifies. Others are counted (`untrusted_count()`), logged
   as an event without paths, kept until the normal age limit and never opened or deleted for being untrusted.
   Snapshots of builds before this change (version 1, no seal) are untrusted by this rule.
3. **Restore.** `get()` refuses an untrusted snapshot (`recovery_untrusted`, 409) and a changed file
   (`recovery_damaged`, 409). After the private copy is made, its SHA-256 must equal the sealed digest, so a file swapped
   between the check and the copy is refused. The private copy then goes through the unchanged opening path: path rules,
   validation in a limited process, macro refusal, and the opening gate for snapshots of documents that came from user
   files (`origin` is under the seal, so it cannot be relabelled to bypass the gate).
4. **No overwrite.** A restored document is untitled and unsaved; Save asks for a name. The original is never written.
5. **Closed by default.** Where no key can be had (not Windows, key store failure) nothing is offered. macOS Keychain and
   Linux Secret Service implementations belong to the platform branches (ADR 0010/0011); until they exist recovery is
   gated there.

## Residual risks
- A program running as the same Windows user can ask DPAPI for the key and forge seals. The seal defends against other
  accounts, copied or stolen disks, planted or stale folders and edits made while the application is not running, not
  against code running as this user (the same limit as `core/dpapi.py`).
- A snapshot written by the application is sealed even if the document was hostile; that is why validation, macro refusal
  and the opening gate still run at restore.
- A forged-then-deleted key file makes earlier snapshots untrusted (data not lost, not offered). Losing the Windows
  profile loses the key.

## Tests
TEST-REC-01..11 (`tests/engine/test_recovery_trust.py`): sealed snapshot offered; changed description (origin, title,
source name, time) loses the seal; file and record changed together is untrusted; moved or copied folder; another key;
version 1 kept and not offered; missing or malformed seal; no key; key under DPAPI with its own purpose; file swapped
after the check; untrusted refused at restore with nothing reaching an editor. TEST-AUTO-01..22 unchanged apart from the
extra `sha256` field.
