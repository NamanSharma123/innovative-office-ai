# Team contracts: platform work without merge conflicts

Baseline: the `develop` commit the branches below were created from (`git merge-base develop <branch>`; the owner is given its identifier). Rules: no force-push; no
push or merge to `main` without the owner's approval; one pull request per branch into `develop`; Windows must stay green.

## Branches (local, created from the baseline; the owner decides when to push them)
| Branch | Owner | Goal |
|---|---|---|
| `feature/platform-windows` | Windows developer | firewall acceptance, B19, tabs, autosave, recovery, installer; may also be done on `develop` |
| `feature/platform-macos-arm64` | macOS developer (Apple Silicon) | shell, credential delivery, packaging, parser/editor isolation on macOS; Intel is built from the same branch |
| `feature/platform-linux` | Linux developer | same for Ubuntu/Debian (WebKitGTK) |
| `feature/security-acceptance` | security reviewer | acceptance scripts and evidence only; no product code |
| `feature/editor-host-lok` | one developer, after the owner decides ADR 0010 D2 | LibreOfficeKit adapter spike |

## Shared interfaces (change only by agreement: they are the seams)
1. `core/platform_support.py`: the capability table. A port flips a capability to `available` **only in the same commit that adds
   the adapter and its tests**; the test that forbids unearned claims is updated by the reviewer, not by the porter.
2. `engine/embed/host.py` (`EditorHost`) and `engine/embed/agent.py` (`EditorAgent`): the editor seam. Implementations live in
   `engine/embed/<platform>.py` (`windows.py` exists; add `macos.py`, `linux.py`). The command table in `engine/editor_agent.py` and its
   allowlist tests (B22) are **not** platform code and must not be edited by porters.
3. Window shell: today `ioai_launcher/shell.py` is Windows. Port by **adding** `ioai_launcher/shell_macos.py`, `shell_linux.py` and a small
   selector in `__main__.py`; do not edit `shell.py` except for extracting code both need (reviewed by the Windows owner).
4. Isolation: add `engine/isolation_<platform>.py` and `jobs/sandbox_<platform>.py` behind the existing function names; fail closed.
5. Packaging: `scripts/packaging/<platform>/` only; the manifest format (`media/build_media.py`) is shared.
6. Never put paths, user names or `sys.platform` branches into shared business logic: ask `platform_support`.

## File ownership (CODEOWNERS-style; review required from the owner of the area)
- Shared (UI, API, jobs, validators, licensing, tests under `tests/unit|contract|e2e`): maintainers; any port change here needs review from the Windows owner.
- Windows only: `engine/embed/windows.py`, `engine/isolation.py`, `jobs/appcontainer.py`, `security/IoaiEngineFirewall.ps1`, `scripts/packaging/alpha|media`: Windows owner.
- Per platform: `*_macos.py`, `*_linux.py`, `scripts/packaging/macos|linux`: that platform's owner.
- `docs/platform/*`, `docs/platform/PLATFORM-VERIFICATION-MATRIX.md`: each owner updates only their own platform column.

## Per-platform start instructions
**Windows x64**: Python 3.14, Node, `uv`; `scripts\check.ps1`; run the app `D:\...\installed-<date>\app\InnovativeOfficeAI.exe`; pytest basetemp on a drive whose
ancestor folders have no foreign write access (the private-folder check is strict).
**macOS ARM64 / Intel**: Python 3.14 (arm64 build for Apple Silicon; a separate x86_64 environment for Intel, never a Rosetta
shortcut counted as Intel acceptance); `uv pip install -r requirements/runtime.lock` must resolve (pyobjc pins are already in the lock);
first milestone: `python -m ioai_launcher --platform-report` and `--check` pass natively; second: `shell_macos.py` opens the UI with
all guards (no navigation off `127.0.0.1`, no permissions, no new windows, no downloads) and a test per guard; third: credential delivery per ADR 0010 D1.
**Linux (Ubuntu 24.04/Debian 12)**: system packages `python3-gi gir1.2-webkit2-4.1` (offline bundle later); same milestones.
**Security acceptance**: Windows firewall package `scripts/qa/collaborator/HANDOVER.md`; macOS/Linux isolation acceptance procedures are written by the
porter together with the isolation adapter (network capture on native hardware), reviewed before any capability is flipped.

## Merge and test plan
1. Each branch: `python -m ioai_launcher --platform-report` output attached to the PR; native tests listed as PASS/FAIL/NOT RUN with the command.
2. CI-equivalent on each native OS before merge: ruff, mypy, pytest (Windows-only tests skip with "NOT RUN", never pass), frontend checks.
3. Merge order: `develop` ← windows work continuously; platform branches rebase onto `develop` weekly (no merge commits of `main` into them); the editor
   host decision (D2) before any `editor_host` capability changes.
4. A platform's column in the matrix changes only with evidence in the PR (installed package, screenshots, test output).
