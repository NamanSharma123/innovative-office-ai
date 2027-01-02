# Team synchronization (2026-12-18)

## Common baseline
`origin/develop` and `origin/main` are at `e4497fb`. Everything newer is local to the owner's computer until published.
Local `develop` tip (the baseline for platform branches) is the commit named in the owner message of the day; the commits
that collaborators need on top of `e4497fb`: `9ff812d` (firewall acceptance package), `e25185c` (Recent Documents fix),
`3e3409d` (platform seam, audit, matrix, contracts) and the bootstrap-cookie commit that follows it.

## Receiving the Windows security collaborator's three commits (e503c22, 2aeed91, 0dd018a)
They are not in the owner's repository: no remote branch exists and no bundle file was found. Preferred private transfer
(no public push needed), run by the collaborator on their clone:
```
git bundle create windows-security-acceptance.bundle e4497fb..feature/windows-security-acceptance
git bundle verify windows-security-acceptance.bundle
(Get-FileHash windows-security-acceptance.bundle).Hash
```
Send the file and the hash privately. The owner's side imports it **into a new local branch only**:
```
git fetch <path>\windows-security-acceptance.bundle feature/windows-security-acceptance:review/windows-security-acceptance
git log --oneline e4497fb..review/windows-security-acceptance
git diff --stat develop...review/windows-security-acceptance
git merge-tree --write-tree develop review/windows-security-acceptance
```
Review checklist before any merge: (1) shared-file edits (anything outside the collaborator's files in TEAM-CONTRACTS.md);
(2) `scripts/security/firewall/IoaiEngineFirewall.ps1` changed means its SHA-256 pin must change in `Install-Engine.ps1`
(`$firewallHash`), `engine/protection_setup.py`, and the packaged copies, and the engine pack, media manifest and collaborator
package must be rebuilt from the merged commit; (3) no test weakened (diff of `tests/`), skips counted as NOT RUN; (4) no
secrets or machine names; (5) targeted tests plus `tests/security`, `tests/engine` (non-interactive), `tests/unit`.

## Publication
The repository `NamanSharma123/innovative-office-ai` is **PUBLIC** (checked 2026-12-18). The security implementation
details being added (isolation designs, bypass tests, firewall acceptance, cookie-session threat model) should not be
published there. Decision needed from the owner: make the repository private (GitHub Settings > Danger Zone; the owner's action),
or keep these branches local and exchange bundles. Until decided nothing is pushed.

## Common baseline after integration (2026-12-18)

`origin/main` = `origin/develop` = `7a388f858123cd49d81e199aac62e52ade3d76b4`. It contains the Windows collaborator's `3727271` and the macOS collaborator's `7e8612b`..`a0213d6` as real ancestors (attribution kept).

Safe synchronisation (keeps local work; nothing is discarded):
```
git fetch origin
git branch backup/my-work-$(date +%Y%m%d) HEAD          # a copy of what you have now
git switch -c integration-check origin/develop           # look at the baseline first
git switch <your-feature-branch>
git merge origin/develop                                 # or: git rebase origin/develop, only if the branch is private to you
```
Windows security branch: `feature/windows-security-acceptance` (public: `...-public`); macOS: `feature/macos-native`. Start new work from `origin/develop`. Owners: Windows security = firewall, UNO, isolation files; macOS = `ioai_launcher/macos.py`, `jobs/macos_worker.py`, LOK spike; shared files (`core/platform_support.py`, `config/urls.py`, `__main__.py`, matrices) need a note in the pull request. Native regression for macOS: `python -m pytest tests/native tests/unit tests/security -q` on the Mac; record PASS/FAIL/NOT RUN with the command.
